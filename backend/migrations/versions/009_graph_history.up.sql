-- Each committed tenant revision denotes an immutable set of graph inserts.
-- Updating the tenant row orders concurrent writers. Rolled-back increments
-- disappear with the records they would have identified.
ALTER TABLE mimirdata.tenant
    ADD COLUMN graph_revision bigint NOT NULL DEFAULT 0,
    ADD COLUMN graph_history_floor bigint NOT NULL DEFAULT 0;
ALTER TABLE mimirdata.artifact ADD COLUMN graph_revision bigint NOT NULL DEFAULT 0;
ALTER TABLE mimirdata.relation ADD COLUMN graph_revision bigint NOT NULL DEFAULT 0;

CREATE TABLE mimirdata.graph_observation (
    tenant_id integer NOT NULL REFERENCES mimirdata.tenant(id) ON DELETE CASCADE,
    revision bigint NOT NULL,
    first_seen timestamptz NOT NULL,
    last_seen timestamptz NOT NULL CHECK (last_seen >= first_seen),
    PRIMARY KEY (tenant_id, revision)
);

CREATE FUNCTION mimirdata.stamp_graph_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    -- Repairs and removal can destroy data needed to reconstruct older views.
    IF TG_OP = 'DELETE' THEN
        UPDATE mimirdata.tenant SET graph_revision = graph_revision + 1,
            graph_history_floor = graph_revision + 1 WHERE id = OLD.tenant_id;
        RETURN OLD;
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.tenant_id <> OLD.tenant_id THEN
        UPDATE mimirdata.tenant SET graph_revision = graph_revision + 1,
            graph_history_floor = graph_revision + 1 WHERE id = OLD.tenant_id;
    END IF;
    UPDATE mimirdata.tenant SET graph_revision = graph_revision + 1,
        graph_history_floor = CASE WHEN TG_OP = 'UPDATE' THEN graph_revision + 1
                                   ELSE graph_history_floor END
        WHERE id = NEW.tenant_id RETURNING graph_revision INTO NEW.graph_revision;
    RETURN NEW;
END
$$;

CREATE TRIGGER artifact_history BEFORE INSERT OR UPDATE OR DELETE ON mimirdata.artifact
FOR EACH ROW EXECUTE FUNCTION mimirdata.stamp_graph_revision();
CREATE TRIGGER relation_history BEFORE INSERT OR UPDATE OR DELETE ON mimirdata.relation
FOR EACH ROW EXECUTE FUNCTION mimirdata.stamp_graph_revision();

-- TRUNCATE has no row triggers and can remove evidence across every tenant.
CREATE FUNCTION mimirdata.invalidate_truncated_graph() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE mimirdata.tenant SET graph_revision = graph_revision + 1,
        graph_history_floor = graph_revision + 1;
    RETURN NULL;
END
$$;
CREATE TRIGGER artifact_history_truncate AFTER TRUNCATE ON mimirdata.artifact
FOR EACH STATEMENT EXECUTE FUNCTION mimirdata.invalidate_truncated_graph();
CREATE TRIGGER relation_history_truncate AFTER TRUNCATE ON mimirdata.relation
FOR EACH STATEMENT EXECUTE FUNCTION mimirdata.invalidate_truncated_graph();
