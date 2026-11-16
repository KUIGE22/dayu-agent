-- 将原零增量 Q76 接到同一 Q85 的历史前缀；复用原回执编码、首写门及权限。
DO $install$
DECLARE
    observe constant regprocedure:=
        'dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1(uuid,uuid,bigint,character,character,uuid,bigint)'::regprocedure;
    target regprocedure;
    predecessor pg_proc;
    installed pg_proc;
    successor text;
    definition text;
    invalid constant text:='MIXED_NO_EFFECT_CUT_INSTALL_CONFLICT';
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

    FOR target IN SELECT candidate FROM unnest(ARRAY[
        observe,
        'dayu_platform.stage_held_common_outcome_v2(uuid,uuid,bigint,character,uuid,bigint,character)'::regprocedure
    ]) candidate LOOP
        SELECT * INTO STRICT predecessor FROM pg_proc WHERE oid=target;
        IF predecessor.proowner<>'dayu_platform_function_owner'::regrole OR NOT predecessor.prosecdef
           OR encode(sha256(convert_to(predecessor.prosrc,'UTF8')),'hex') IS DISTINCT FROM
              (CASE WHEN target=observe THEN '45fe61e4270a7c5ca49b283cf8604b2c4d69620262e753c16c98dcd1f6343934'
                    ELSE '9342fa1f5d864b10562ee4ca5c2b1be19602cec87791fbab9bd1882c23a5e159' END) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
        successor:=predecessor.prosrc;
        IF target=observe THEN
            successor:=replace(successor,$before$    FOR UPDATE;

    SELECT x.* INTO STRICT effect$before$,$after$    FOR UPDATE NOWAIT;

    SELECT x.* INTO STRICT effect$after$);
            successor:=replace(successor,$before$      AND (x.economic_commit_ordinal, x.economic_manifest_root_sha256, x.economic_commit_sha256)
        = (cut.economic_commit_ordinal, cut.economic_manifest_root_sha256, cut.economic_commit_sha256)$before$,$after$      AND x.economic_commit_ordinal BETWEEN 1 AND cut.economic_commit_ordinal$after$);
            successor:=replace(successor,$before$    IF (effect.created_at <= cut.cut_observed_at AND admission.created_at=effect.created_at$before$,$after$    -- 较早的 ADMISSION 必须属于同一 Q85 的完整、原生经济前缀。
    IF effect.economic_commit_ordinal < cut.economic_commit_ordinal THEN
        PERFORM dayu_platform._outcome_cut_ledger_v1(cut);
    ELSIF (effect.economic_manifest_root_sha256,effect.economic_commit_sha256)
        IS DISTINCT FROM (cut.economic_manifest_root_sha256,cut.economic_commit_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;
    IF (isfinite(effect.created_at) AND effect.created_at<=least(common.as_of_at,common.cutoff_at,cut.cut_observed_at)
        AND admission.created_at=effect.created_at$after$);
            successor:=replace(successor,$before$               = (cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
                  cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256,
                  cut.economic_commit_ordinal,cut.economic_manifest_root_sha256,cut.economic_commit_sha256)$before$,$after$               = (effect.tenant_id,effect.experiment_id,effect.experiment_version,effect.experiment_config_sha256,
                  effect.arm_id,effect.arm_code,effect.portfolio_id,effect.portfolio_version,effect.portfolio_sha256,
                  effect.economic_commit_ordinal,effect.economic_manifest_root_sha256,effect.economic_commit_sha256)$after$);
            IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'9959a09e5a4d3eb751517bb4cf192ca44bb7009a304bf020dfdeec053371c88e' THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
            END IF;
        ELSE
            successor:=replace(successor,$before$                WHERE x.state='SETTLED' AND u.eligibility_result='ELIGIBLE'$before$,$after$                WHERE u.eligibility_result='ELIGIBLE'
                  AND (x.state='SETTLED' OR (x.arm_code IN ('A1','A2') AND x.state='NO_EFFECT_CLOSED'))$after$);
            successor:=replace(successor,$before$        PERFORM dayu_platform._persist_held_settled_observation_v2(boundary,cut,checkpoint,first_capture);$before$,$after$        IF checkpoint.state='NO_EFFECT_CLOSED' THEN
            PERFORM dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1(
                p_tenant,p_snapshot,p_snapshot_version,p_snapshot_hash,cut.ledger_cut_sha256,
                checkpoint.checkpoint_id,checkpoint.checkpoint_version);
        ELSE
            PERFORM dayu_platform._persist_held_settled_observation_v2(boundary,cut,checkpoint,first_capture);
        END IF;$after$);
            successor:=replace(successor,$before$    RETURN;
EXCEPTION WHEN no_data_found OR too_many_rows THEN$before$,$after$    RETURN;
EXCEPTION WHEN lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='OUTCOME_SETTLED_STAGE_CHECKPOINT_LOCKED';
WHEN no_data_found OR too_many_rows THEN$after$);
            IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'083f2b518060201edb025b7080ec546af5e61f1901ba4ff82b0b20617304d108' THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
            END IF;
        END IF;
        definition:=pg_get_functiondef(target);
        IF length(definition)-length(replace(definition,predecessor.prosrc,''))<>length(predecessor.prosrc) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
        EXECUTE replace(definition,predecessor.prosrc,successor);
        SELECT * INTO STRICT installed FROM pg_proc WHERE oid=target;
        IF installed.prosrc IS DISTINCT FROM successor
           OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(predecessor)-'prosrc') THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
    END LOOP;
END;
$install$;
