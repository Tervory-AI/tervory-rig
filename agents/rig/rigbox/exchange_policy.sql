DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_policies WHERE schemaname='agent_rig' AND tablename='catalogue_exchange' AND policyname='tenant_access') THEN
        CREATE POLICY tenant_access ON agent_rig.catalogue_exchange
          USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
          WITH CHECK (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
    END IF;
END $$;
