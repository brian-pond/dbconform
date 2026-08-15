-- Purchasing documents and stock movement ledger

-- Purchase Order statuses
CREATE TYPE po_status AS ENUM ('draft', 'submitted', 'confirmed', 'receiving', 'closed', 'cancelled');

CREATE TABLE purchase_order (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    po_number           text NOT NULL UNIQUE,
    status              po_status NOT NULL DEFAULT 'draft',
    supplier_id         bigint NOT NULL REFERENCES supplier(id) ON DELETE RESTRICT,
    bill_to_id          bigint REFERENCES supplier(id) ON DELETE RESTRICT,
    freight_account_id  bigint REFERENCES supplier(id) ON DELETE RESTRICT,
    order_date          date NOT NULL DEFAULT CURRENT_DATE,
    expected_date       date,
    notes               text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT po_number_not_empty CHECK (length(trim(po_number)) > 0),
    CONSTRAINT po_expected_date_after_order CHECK (expected_date IS NULL OR expected_date >= order_date)
);

CREATE INDEX purchase_order_supplier_idx ON purchase_order (supplier_id);
CREATE INDEX purchase_order_status_idx ON purchase_order (status) WHERE status NOT IN ('closed', 'cancelled');
CREATE INDEX purchase_order_order_date_idx ON purchase_order (order_date);

CREATE TABLE purchase_order_line (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    purchase_order_id   bigint NOT NULL REFERENCES purchase_order(id) ON DELETE CASCADE,
    line_no             int NOT NULL,
    item_id             bigint NOT NULL REFERENCES item(id) ON DELETE RESTRICT,
    producer_id         bigint NOT NULL REFERENCES producer(id) ON DELETE RESTRICT,
    ordered_qty         numeric(18, 4) NOT NULL,
    unit_price          numeric(18, 4) NOT NULL,
    notes               text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT pol_unique_line UNIQUE (purchase_order_id, line_no),
    CONSTRAINT pol_ordered_qty_positive CHECK (ordered_qty > 0),
    CONSTRAINT pol_unit_price_non_negative CHECK (unit_price >= 0)
);

CREATE INDEX pol_item_idx ON purchase_order_line (item_id);
CREATE INDEX pol_producer_idx ON purchase_order_line (producer_id);

-- Receipt: separate document from PO.
-- "Ordered 40 cases, received 37" is the normal case.
CREATE TYPE receipt_status AS ENUM ('draft', 'posted', 'cancelled');

CREATE TABLE receipt (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    receipt_number      text NOT NULL UNIQUE,
    status              receipt_status NOT NULL DEFAULT 'draft',
    purchase_order_id   bigint NOT NULL REFERENCES purchase_order(id) ON DELETE RESTRICT,
    receipt_date        date NOT NULL DEFAULT CURRENT_DATE,
    notes               text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT receipt_number_not_empty CHECK (length(trim(receipt_number)) > 0)
);

CREATE INDEX receipt_po_idx ON receipt (purchase_order_id);
CREATE INDEX receipt_date_idx ON receipt (receipt_date);

CREATE TABLE receipt_line (
    id                      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    receipt_id              bigint NOT NULL REFERENCES receipt(id) ON DELETE CASCADE,
    line_no                 int NOT NULL,
    po_line_id              bigint NOT NULL REFERENCES purchase_order_line(id) ON DELETE RESTRICT,
    received_qty            numeric(18, 4) NOT NULL,
    -- Catch weight: parallel quantity, not a UOM conversion
    catch_weight_qty        numeric(18, 4),
    notes                   text,
    created_at              timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT rl_unique_line UNIQUE (receipt_id, line_no),
    CONSTRAINT rl_received_qty_positive CHECK (received_qty > 0),
    CONSTRAINT rl_catch_weight_non_negative CHECK (catch_weight_qty IS NULL OR catch_weight_qty >= 0)
);

-- Stock Movement Ledger: immutable, append-only
-- Balance is derived as SUM over movements, never a mutable qty_on_hand column.
CREATE TYPE movement_type AS ENUM (
    'receipt',          -- goods received from supplier
    'adjustment_in',    -- inventory correction, positive
    'adjustment_out',   -- inventory correction, negative
    'transfer_in',      -- from another location (future)
    'transfer_out',     -- to another location (future)
    'sale',             -- goods shipped to customer (future)
    'return_in',        -- customer return (future)
    'return_out'        -- return to supplier (future)
);

CREATE TABLE stock_movement (
    id                      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    movement_type           movement_type NOT NULL,
    item_id                 bigint NOT NULL REFERENCES item(id) ON DELETE RESTRICT,
    -- Grain columns: item + location + lot. Location and lot nullable initially.
    -- The grain cannot change later; attributes can be added as nullable columns.
    location_id             bigint,  -- FK to warehouse_location when that exists
    lot_id                  bigint,  -- FK to lot when that exists
    -- Quantities: base UOM qty is always present; catch weight is parallel, not converted
    qty                     numeric(18, 4) NOT NULL,
    catch_weight_qty        numeric(18, 4),
    -- Value: movement carries unit cost for COGS/inventory valuation
    -- Quantity-only would force a second structure later.
    unit_cost               numeric(18, 4) NOT NULL,
    -- Source document reference (polymorphic)
    source_type             text NOT NULL,
    source_id               bigint NOT NULL,
    source_line_id          bigint,
    movement_date           date NOT NULL DEFAULT CURRENT_DATE,
    posted_at               timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT sm_source_type_valid CHECK (source_type IN ('receipt', 'adjustment', 'transfer', 'sale', 'return'))
);

-- Primary query pattern: balance by item (and location/lot when populated)
CREATE INDEX stock_movement_item_idx ON stock_movement (item_id);
CREATE INDEX stock_movement_item_location_idx ON stock_movement (item_id, location_id) WHERE location_id IS NOT NULL;
CREATE INDEX stock_movement_date_idx ON stock_movement (movement_date);
CREATE INDEX stock_movement_source_idx ON stock_movement (source_type, source_id);

-- On-hand accessor: always use this function, never inline SUM.
-- This allows introducing a derived balance table (InventSum pattern) later
-- as a one-place change.
CREATE OR REPLACE FUNCTION get_on_hand(p_item_id bigint, p_location_id bigint DEFAULT NULL)
RETURNS numeric(18, 4) AS $$
    SELECT COALESCE(SUM(qty), 0)
    FROM stock_movement
    WHERE item_id = p_item_id
      AND (p_location_id IS NULL OR location_id = p_location_id);
$$ LANGUAGE sql STABLE;
