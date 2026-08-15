-- Party/Account tables
-- Identifier type uses bigint; may become UUID or UUIDv7.

CREATE TABLE legal_entity (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            text NOT NULL,
    address_line1   text,
    address_line2   text,
    city            text,
    state_province  text,
    postal_code     text,
    country_code    char(2),
    tax_id          text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT legal_entity_name_not_empty CHECK (length(trim(name)) > 0)
);

CREATE INDEX legal_entity_name_idx ON legal_entity (name);

-- Supplier: 1:1 extension of legal_entity for "who do I order from / pay"
CREATE TABLE supplier (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    legal_entity_id     bigint NOT NULL UNIQUE
                        REFERENCES legal_entity(id) ON DELETE RESTRICT,
    supplier_code       text NOT NULL UNIQUE,
    default_bill_to_id  bigint
                        REFERENCES supplier(id) ON DELETE SET NULL,
    payment_terms_days  int NOT NULL DEFAULT 30,
    is_active           boolean NOT NULL DEFAULT true,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT supplier_code_not_empty CHECK (length(trim(supplier_code)) > 0),
    CONSTRAINT supplier_payment_terms_positive CHECK (payment_terms_days >= 0)
);

CREATE INDEX supplier_legal_entity_idx ON supplier (legal_entity_id);

-- Producer: 1:1 extension of legal_entity for "who grew/raised/made this"
-- A dual-role entity (producer selling direct) has rows in both tables
-- sharing the same legal_entity_id.
CREATE TABLE producer (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    legal_entity_id     bigint NOT NULL UNIQUE
                        REFERENCES legal_entity(id) ON DELETE RESTRICT,
    producer_code       text NOT NULL UNIQUE,
    is_active           boolean NOT NULL DEFAULT true,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT producer_code_not_empty CHECK (length(trim(producer_code)) > 0)
);

CREATE INDEX producer_legal_entity_idx ON producer (legal_entity_id);
