-- Item and Unit of Measure
-- One base UOM per item; documents convert at entry.
-- Catch weight is NOT a UOM conversion—it's a parallel quantity on movement rows.

CREATE TABLE unit_of_measure (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    uom_code        text NOT NULL UNIQUE,
    uom_name        text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT uom_code_not_empty CHECK (length(trim(uom_code)) > 0)
);

-- Seed common units
INSERT INTO unit_of_measure (uom_code, uom_name) VALUES
    ('EA', 'Each'),
    ('CS', 'Case'),
    ('LB', 'Pound'),
    ('KG', 'Kilogram'),
    ('OZ', 'Ounce'),
    ('GAL', 'Gallon'),
    ('L', 'Liter');

CREATE TABLE item (
    id                      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_code               text NOT NULL UNIQUE,
    description             text NOT NULL,
    base_uom_id             bigint NOT NULL
                            REFERENCES unit_of_measure(id) ON DELETE RESTRICT,
    is_catch_weight         boolean NOT NULL DEFAULT false,
    catch_weight_uom_id     bigint
                            REFERENCES unit_of_measure(id) ON DELETE RESTRICT,
    is_active               boolean NOT NULL DEFAULT true,
    created_at              timestamptz NOT NULL DEFAULT now(),
    updated_at              timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT item_code_not_empty CHECK (length(trim(item_code)) > 0),
    CONSTRAINT item_description_not_empty CHECK (length(trim(description)) > 0),
    -- Catch-weight items must have a weight UOM specified
    CONSTRAINT item_catch_weight_uom_required
        CHECK (NOT is_catch_weight OR catch_weight_uom_id IS NOT NULL)
);

CREATE INDEX item_description_idx ON item USING gin (to_tsvector('english', description));

-- UOM conversion factors for display/entry purposes
-- The ledger always stores base UOM quantities; conversions are for UI convenience.
CREATE TABLE item_uom_conversion (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id         bigint NOT NULL REFERENCES item(id) ON DELETE CASCADE,
    from_uom_id     bigint NOT NULL REFERENCES unit_of_measure(id) ON DELETE RESTRICT,
    to_base_factor  numeric(18, 8) NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT item_uom_conversion_unique UNIQUE (item_id, from_uom_id),
    CONSTRAINT item_uom_conversion_factor_positive CHECK (to_base_factor > 0)
);
