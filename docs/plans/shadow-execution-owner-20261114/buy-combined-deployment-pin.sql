-- Isolated v6 successor for an independently approved combined BUY config.
-- Original ADMISSION-only config identity and execution result remain valid.
-- The additional manifest closes reviewed non-system routine calls over the
-- first BUY FILL stages, with original routine identities from frozen sources.
CREATE FUNCTION dayu_shadow_execution._combined_buy_replay_catalog_v1()
RETURNS text LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $catalog$
    SELECT pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
        pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
            n.nspname,c.relname,c.relkind,c.relpersistence,r.rolname,c.relrowsecurity,c.relforcerowsecurity,
            c.relacl::text,
            (SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
                a.attnum,a.attname,pg_catalog.format_type(a.atttypid,a.atttypmod),a.attnotnull,a.attisdropped,
                a.attgenerated,a.attidentity,a.attacl::text,pg_catalog.pg_get_expr(d.adbin,d.adrelid))
                ORDER BY a.attnum)
             FROM pg_catalog.pg_attribute a LEFT JOIN pg_catalog.pg_attrdef d
               ON (d.adrelid,d.adnum)=(a.attrelid,a.attnum)
             WHERE a.attrelid=c.oid AND a.attnum>0),
            (SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
                k.conname,k.contype,k.convalidated,k.condeferrable,k.condeferred,
                pg_catalog.pg_get_constraintdef(k.oid)) ORDER BY k.conname COLLATE pg_catalog."C")
             FROM pg_catalog.pg_constraint k WHERE k.conrelid=c.oid),
            (SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
                i.relname,x.indisvalid,x.indisready,x.indislive,pg_catalog.pg_get_indexdef(i.oid))
                ORDER BY i.relname COLLATE pg_catalog."C")
             FROM pg_catalog.pg_index x JOIN pg_catalog.pg_class i ON i.oid=x.indexrelid WHERE x.indrelid=c.oid),
            (SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
                p.polname,p.polpermissive,p.polcmd,
                ARRAY(SELECT role_name FROM (
                    SELECT CASE WHEN z=0 THEN 'PUBLIC' ELSE z::pg_catalog.regrole::text END AS role_name
                    FROM pg_catalog.unnest(p.polroles) z) names ORDER BY role_name COLLATE pg_catalog."C"),
                pg_catalog.pg_get_expr(p.polqual,p.polrelid),pg_catalog.pg_get_expr(p.polwithcheck,p.polrelid))
                ORDER BY p.polname COLLATE pg_catalog."C")
             FROM pg_catalog.pg_policy p WHERE p.polrelid=c.oid),
            (SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
                t.tgname,t.tgenabled,pg_catalog.pg_get_triggerdef(t.oid)) ORDER BY t.tgname COLLATE pg_catalog."C")
             FROM pg_catalog.pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal))
            ORDER BY c.relname COLLATE pg_catalog."C")::text,'UTF8')),'hex')
    FROM pg_catalog.pg_class c
    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
    JOIN pg_catalog.pg_roles r ON r.oid=c.relowner
    WHERE n.nspname='dayu_shadow_execution'
      AND c.relname IN ('buy_admission_replay_v1','buy_fill_replay_v1');
$catalog$;
ALTER FUNCTION dayu_shadow_execution._combined_buy_replay_catalog_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._combined_buy_replay_catalog_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

CREATE FUNCTION dayu_shadow_execution._reviewed_buy_combined_manifest_v1()
RETURNS TABLE(signature text,descriptor_sha256 text)
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog
AS $manifest$
    VALUES
        ('dayu_platform._economic_q017_full_json_v1_internal(dayu_platform.shadow_position_lots)','3ad0ec2896ec34e3e345357b6809fb69cd0edfeded2539531e84e7e0e620a6c8'),
        ('dayu_platform._economic_q017_hash_json_v1_internal(dayu_platform.shadow_position_lots)','5978bc74b6d3471e242348a8763f5dbca0ccf139d7eced90a7c7cda4c92b504f'),
        ('dayu_platform._economic_q018_hash_json_v1_internal(dayu_platform.shadow_reservations)','77adad4249baa7e64a74af315b5f27b69451efc706ca46214692740760170d1b'),
        ('dayu_platform._economic_q019_full_json_v1_internal(dayu_platform.shadow_ledger_transactions)','86a0b08d7422c055a4d16a027113b20292d719d6081fac3d919579ffd91fdc5b'),
        ('dayu_platform._economic_q020_full_json_v1_internal(dayu_platform.shadow_ledger_postings)','e10601f772a6777d8e9de4e3376aff1a6d9163c1796755afba8d27c027366d5a'),
        ('dayu_platform._economic_q048_full_json_v1_internal(dayu_platform.unit_arm_continuation_checkpoints)','ec746a61f7f9352c5bf0bc55b944949f55830ead43e47a3b6188545f3f531fd0'),
        ('dayu_platform._economic_q074_hash_json_v1_internal(dayu_platform.shadow_projection_receipts)','9f2234871ce8e5c353fb7164eece0aee0fcd88def3f2fc3d6dd250a03405836a'),
        ('dayu_platform._ledger_assert_fill_source_v2(dayu_platform.shadow_fills)','6c684bd2e158446cdeaea1f8f518bb82894675513ecbfef82aaa049247147ed6'),
        ('dayu_platform._ledger_assert_source_hashes_v2(dayu_platform.shadow_ledger_transactions,pg_catalog.text,pg_catalog.text)','da06deb027c33cdf508138dcf9f1d76eb137e23238a202a359c77265a760b7f6'),
        ('dayu_platform._ledger_decimal_38_12_json_v2(pg_catalog.numeric)','b5b12fd76ba13710412cac7d51bc6f3dbeffc7d605a98f605c9c1220d9bd5f01'),
        ('dayu_platform._ledger_native_shape_v1_internal(dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings)','61159168d08f757462f3f55757f70878175807d3d178b93f7d12e95b8674ef2e'),
        ('dayu_platform._ledger_opening_plan_v2(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)','718bb47a1bcadcfcbb0650bbba312332aa0645884b3c0163fe4da0c9c9c0fedf'),
        ('dayu_platform._ledger_posting_projection_v2(dayu_platform.shadow_ledger_postings,pg_catalog.text,pg_catalog.text)','50d06d9d0304ad3040175c89617ecb0674452ec2cb52cd0a2651ea5e383597b7'),
        ('dayu_platform._normal_settlement_assert_calendar_v1_internal(dayu_platform.shadow_settlement_obligations,pg_catalog.date)','5691d85114a0cc92e6f9246b5e1883633d6715bf56b29f39ff05dda7dd44d841'),
        ('dayu_platform._normal_settlement_knowledge_prefix_v1_internal(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)','1b3839af25a87ed91b5de976caa0d212a2d21b43be3d520995e5c001bd1bba46'),
        ('dayu_platform._normal_settlement_q021_hash_v1_internal(dayu_platform.shadow_settlement_obligations)','48af1a92d21edfced67db5ea4a713f04bc75199a81a9921864c773489f932a67'),
        ('dayu_platform._rr_g02_check_funding_items_v1(pg_catalog.json)','2c4f46a764d9ae94660504bfb83b336ec6b8062faf8343cb8da1223b2b5cf029'),
        ('dayu_platform._rr_g02_check_opening_funding_v1(pg_catalog.json,pg_catalog.json)','f4ee663719704ce4d692fc4beb29933eb1e6bad0b7f06d9749657429aeb9dd69'),
        ('dayu_platform._rr_g02_funding_cash_facts_v1(pg_catalog.json)','26a433f3d931fd08eeee6a14cfad52f4ee192a2678c23acc5866b2f84a6df661'),
        ('dayu_platform._rr_g02_funding_declaration_v1(pg_catalog.json)','e6e3986fa632e12b995c482de983b3d1c08df406c12e48e5edbc2c7331db8c9f'),
        ('dayu_platform._rr_g02_funding_lot_facts_v1(pg_catalog.json)','ee604b845c46026c3023b19d36d5504855415b214d2ae52c11784cc0496e29ee'),
        ('dayu_platform._rr_g02_opening_cash_facts_v1(pg_catalog.json)','1457cbfda95732ca1129ff87542d24f8f0eb687bc35bfc49674c95301db0520e'),
        ('dayu_platform._rr_g02_opening_lot_facts_v1(pg_catalog.json)','7ad729b4f2d1eb309f25d0563863ce131fb66137668478cddac1e270bee1734b'),
        ('dayu_platform._rr_t_absentlotv1_6b2cd188(pg_catalog.json)','153aee1cc2e032c3a6f8885b2551106fc93985056171f882849de43f50d203da'),
        ('dayu_platform._rr_t_accountselectionv1_2de9c9b7(pg_catalog.json)','7913580f2df1d8bf1ca16c73460c7194666f0c6aae1c4cf8bc9d832b50c1fa20'),
        ('dayu_platform._rr_t_actioncoveragev1_094943f4(pg_catalog.json)','4982bc0b8e6e13a8c44bd24b53e00af2f567a31fc385adaf12659c678c225087'),
        ('dayu_platform._rr_t_artifactsourcev1_dd914a36(pg_catalog.json)','3493d55e8ea05b8912737106ad5e98213777ba7b443db6cae3987117d20d1668'),
        ('dayu_platform._rr_t_asciiidentifier_b9afd0e9(pg_catalog.json)','8ae4ad1ec10864402295aa8b907f2a1271d3e7ba3a82bd502fa419bb7e14479c'),
        ('dayu_platform._rr_t_authorizedsimulationfundingdeclarationv1_cbc9f997(pg_catalog.json)','f0edb7217b258361e701d6f9fb4ef26685e18f286f6c21782fe3463f97d379c5'),
        ('dayu_platform._rr_t_baselineinputpayloadv1_24784d83(pg_catalog.json)','d9b8797f56af657c50c4427febff6777f48f8a0efc10404f360cc2cc2ea1f745'),
        ('dayu_platform._rr_t_baselinescopev1_7f26c0f2(pg_catalog.json)','b36137d3628699c1a9ce466db85d585ce27b9804a72da1a696f81849d03d5b2d'),
        ('dayu_platform._rr_t_baselineunitv1_a527129b(pg_catalog.json)','02654af5a6fc309624d13b53b9b21e1bdcd0c3ad151358f541eda1abd494d30d'),
        ('dayu_platform._rr_t_boundednfctext_0576fb84(pg_catalog.json)','727ab438a21b4ca26c4489a0cfbce40e4e0cfbe9ec113a7d1a0c2e9b872d41ae'),
        ('dayu_platform._rr_t_boundedthresholdcode_b70d9779(pg_catalog.json)','0afa5876e43a38140da105c913a901d55a567a842b38bc40606e18eaae9766b9'),
        ('dayu_platform._rr_t_briefmetricselectorv1_803b60bd(pg_catalog.json)','de6cdf987445832474ebd69be8dd1dcd4bba940b55cc9f43e45447950572ccc7'),
        ('dayu_platform._rr_t_briefpolicybodyv1_204aa1c9(pg_catalog.json)','a89d2495fa3d15902183f257851aebfb68d261bfd0dd4130d964d6ef679cf700'),
        ('dayu_platform._rr_t_briefthresholdrulev1_a51fa88d(pg_catalog.json)','42cb629df6338deb3aeb155bbd76e546935fc09a5778fed69ff7e47dd40e48b6'),
        ('dayu_platform._rr_t_calendarpayloadv1_540367ce(pg_catalog.json)','9b02bffb8f2efb3c77ca7cb522277c8f32890fdd46393880705c8294c1aecd0d'),
        ('dayu_platform._rr_t_calendarselectionv1_dd37287f(pg_catalog.json)','6825fde221a027bc319ba41fdd49408b31ba564d64fece4fc639dcf6bb393b1a'),
        ('dayu_platform._rr_t_calendarsessionv1_5b00f185(pg_catalog.json)','6ce2aa7ad42c2f2e46d3b526a2eb5e3e158736f57a45086ae5eaf42cc1c47e1f'),
        ('dayu_platform._rr_t_calibrationselectorv1_c865829c(pg_catalog.json)','0eb394e5bebecdb99ebd4af412cde7d4a9acb8ff6cc21d642c464b0e5afe7e11'),
        ('dayu_platform._rr_t_canonicalbase64_3e3c31d0(pg_catalog.json)','e01ad53df70f0d87ccd453c33b39f5ec9fe3ca80932b8a1b924add1da0a23d93'),
        ('dayu_platform._rr_t_cohortrateselectorv1_fddf7a9a(pg_catalog.json)','bb296940a09e452f2425eafd4e2160f46d9f6e3ea5270c432e642c42c1bf1ce1'),
        ('dayu_platform._rr_t_corporateactionpayloadv1_d34ca992(pg_catalog.json)','009b3590753fab0127df4a7048605fe1b1833601616144c8e6fc4082140dc67c'),
        ('dayu_platform._rr_t_corporateactionv1_13e2e0c1(pg_catalog.json)','c5861315938a50e1bea7c6c5e27bc23e8c43430129ef6858814fe3075b62da57'),
        ('dayu_platform._rr_t_costtotalselectorv1_06cc5ed2(pg_catalog.json)','df1c485c2a875ed2fe016724c09eab3403c2c4b7a2219e8ec0e8111fb41b0d22'),
        ('dayu_platform._rr_t_currencycode_125806f2(pg_catalog.json)','79f8937ff1f76004590e1f53c922a09ff462c8cd483c8d600d551a82c721e3c1'),
        ('dayu_platform._rr_t_currencyunitv1_6fd1494e(pg_catalog.json)','ec178529081023ef29a3bf9ddc64dfe0f0fa8c97b00913497fcc7f89e5a2b21a'),
        ('dayu_platform._rr_t_datasnapshotpayloadv1_f2e4ba92(pg_catalog.json)','b03021a21ef594cf3dda4d96dabec47e596a5cfbf38d5eb027ff18cbc2153469'),
        ('dayu_platform._rr_t_economiccapturepayloadv1_35ee8509(pg_catalog.json)','44ebb545b23b9342b2ae8b27cd206365580582dc0fd9feb13c4dba1f7b63975d'),
        ('dayu_platform._rr_t_economiccommitv1_596bf612(pg_catalog.json)','ea887e59ca812926d69a441177fb5052debf6780ecf3ed94a1708e4dcb0eae0d'),
        ('dayu_platform._rr_t_economicscopev1_0431fa0d(pg_catalog.json)','329f0fc366bc12444f492a6a36b61a091492aca1dc4304f8da9f6e48b84232da'),
        ('dayu_platform._rr_t_enum_all_support_caution_reject_abstain_a7c3b15c(pg_catalog.json)','933e5bee4e7d2ad19684aa2c46f203c63dfc185e46b587a4e9a32812878d7be8'),
        ('dayu_platform._rr_t_enum_at_least_at_most_3a517011(pg_catalog.json)','58af8be17b474df4c240eefc101e934802f063897d14b029cc91401f6be16781'),
        ('dayu_platform._rr_t_enum_branch_leaf_2e8c96ac(pg_catalog.json)','a9158138ec0291b1b311cb4df0ca521408cb10922a808e522f15c8723f26b46f'),
        ('dayu_platform._rr_t_enum_coverage_ppm_abstention_ppm_confidence_8cd65cdc(pg_catalog.json)','f40c45124387e73724c6a2ade5df2e5112d2345561390fd1497d1ba835dbb46e'),
        ('dayu_platform._rr_t_enum_i32_ppm_i64_ppm_i38_minor_9c618567(pg_catalog.json)','99d6dfbfc9def7f8424c7b70631815d01c8cc4ef35ec12857aace80c4c0e5b58'),
        ('dayu_platform._rr_t_enum_inline_resource_ref_38bd024b(pg_catalog.json)','fcf3d27ed25ebbc474447066ef7705086d9d1a79e8dd1e3c7792f6823743b9b4'),
        ('dayu_platform._rr_t_enum_mark_official_unadjusted_close_5f4f767d(pg_catalog.json)','d8a9261786b543c38d507fe5994b270b896b7d47e06c7d5a5e38d8e943cf652e'),
        ('dayu_platform._rr_t_enum_open_closed_holiday_5ebbb074(pg_catalog.json)','ac35d5c32f4cb63700256e7e959aa2a030bc79889e7e78b437b172089542e1a7'),
        ('dayu_platform._rr_t_enum_opening_cash_opening_position_8dddea6c(pg_catalog.json)','f84242cee5905f09f590ef4687868a967abc0ec3fe01eb30dd35ea749376c442'),
        ('dayu_platform._rr_t_enum_outcome_as_of_market_close_4813d6b5(pg_catalog.json)','1129e638ddee4aa938163b351d677bce4373359e0c24e35dd38042aa5990ec9d'),
        ('dayu_platform._rr_t_enum_pause_not_met_10a2bc48(pg_catalog.json)','e74fad763d8f088f99c08327f32c6dac0da2ffba84233bdfc5130593cd19733d'),
        ('dayu_platform._rr_t_enum_performance_risk_missingness_cost_cali_989db63f(pg_catalog.json)','d3f185e75ba1d7f8d6c85f93c6e65e475fff045b77c4f68e6f035eb268f4317b'),
        ('dayu_platform._rr_t_enum_q0_a1_a2_6deeb2a3(pg_catalog.json)','a1d37ebd55897362f268ce8fe1ca830ea65535b662dcb8c28f7b5e2c353dceb9'),
        ('dayu_platform._rr_t_enum_q0_a1_q0_a2_a1_a2_42f3a8f3(pg_catalog.json)','df9c18fe76f5b9b16e49f932136f6276325a1dc51839f77f95cc9e77b6970d05'),
        ('dayu_platform._rr_t_enum_require_actual_always_require_actual_f_749ebb9a(pg_catalog.json)','22302bac6ebf6a1dff87c0f85c4a2cded947fa65029d1bba8895f84dff0e2c3c'),
        ('dayu_platform._rr_t_enum_return_ppm_drawdown_ppm_turnover_ppm_e_e4843ac8(pg_catalog.json)','92f656cceeccdd98efd866851517734f87324dd31a9e8049e86d1f7370bdbe8d'),
        ('dayu_platform._rr_t_enum_stop_promotion_3f88b721(pg_catalog.json)','0e374cbfab7121cee8905704062b563f0cf78ae4215c867460f1b68467831626'),
        ('dayu_platform._rr_t_executionpolicypayloadv1_416b918a(pg_catalog.json)','24fe216aca2aecf086d3145875c94f75fc8a2877fd413a423ff51bc2e3a0355a'),
        ('dayu_platform._rr_t_externalgatecodev1_c173dd65(pg_catalog.json)','4846e3f24a097e7398aa81cfb40dce8984d27941c87194e325dd24efac955fa1'),
        ('dayu_platform._rr_t_feecomponentv1_0e9a54ab(pg_catalog.json)','8b89554ba8c681ffd92997e8c4d9c2ae657573c5e8f63e8058a52ecc642c9f0a'),
        ('dayu_platform._rr_t_fullcanonicaldocumentv1_48e33ebe(pg_catalog.json)','461678a28396d790572537c6d0cfec7eb165111fce4600fe0004672c010d42c5'),
        ('dayu_platform._rr_t_fundingcashfactsv1_3b76430e(pg_catalog.json)','315653b1aaa2eb949a24cf45b740bdb4c4e9931a5f361321234145a201079780'),
        ('dayu_platform._rr_t_fundingcashv1_ab0f4f7c(pg_catalog.json)','6f19bc84d931b73b8f8ada932013ecc20c2b19ab1ae811173ad9502fc6e55e68'),
        ('dayu_platform._rr_t_fundingdeclaredcashv1_934f64e1(pg_catalog.json)','4da5dce81ba3e844dd18c8b01866bbf689c781610c196f84d072d0a4c8048596'),
        ('dayu_platform._rr_t_fundingdeclaredlotv1_a31fd458(pg_catalog.json)','7352bc26daf5a1e4a86b1ec0bcc38521d7273c897471a7be67f8c05acf6bc397'),
        ('dayu_platform._rr_t_fundinglotfactsv1_7e61f3bc(pg_catalog.json)','31763eb8f8db52bec0cb83eba45d8ea90346036afc757f169d89632607968bb0'),
        ('dayu_platform._rr_t_fundinglotv1_5af6a2e4(pg_catalog.json)','b4514ac30bd96b420b216766f04c8fbbde10c437bc92b6f6c529e12e7d002521'),
        ('dayu_platform._rr_t_fundingpayloadv1_5cbb15bf(pg_catalog.json)','b2bf449107fe03566365dafba8834bc3ab60c22c36e57673903faa2a598e9f9d'),
        ('dayu_platform._rr_t_h_44bd7ae6(pg_catalog.json)','8b1c616cb909e3840b2314b33e78011fc4536dd1a102102dd56c8725347a23a2'),
        ('dayu_platform._rr_t_i32_be2d2cd0(pg_catalog.json)','92ece58027ec30ea142e460f857bb070b0f14c068668fd2d8b062dbc25922d8c'),
        ('dayu_platform._rr_t_i32nonnegative_f2bb9b99(pg_catalog.json)','adef31513c6ac8122453b3b44f01909c38bd907db021c24d59552bdf944dab41'),
        ('dayu_platform._rr_t_i32positive_185f0593(pg_catalog.json)','c1b2e8b8e449922f90c2a3bed2fc32c680554392bdb97cdbf7a28e49d025214a'),
        ('dayu_platform._rr_t_i38_96f42d8b(pg_catalog.json)','f75578ba602a71f8785fc1893d292210fc6a24bf729e6de26d26f9d790139df8'),
        ('dayu_platform._rr_t_i38nonnegative_2d32fd02(pg_catalog.json)','a0dfaca2d29792956dd92330bede53ab255f81a836fd939500e710bd782e5311'),
        ('dayu_platform._rr_t_i38positive_0a455c49(pg_catalog.json)','05815b5c31783630e111ebdb18eebe0504008b2fec5640787b7d89ca6fd27224'),
        ('dayu_platform._rr_t_i64_c1c7e02d(pg_catalog.json)','feaf67c383cdfa1f12a432947b68616c32ea13c36fcbff5760ea14e9bf7ac74a'),
        ('dayu_platform._rr_t_i64nonnegative_aea0c137(pg_catalog.json)','bbb382cffe2017f82cdbd834ae591e0db9d5d6de887f322b012230b2b22a5cfc'),
        ('dayu_platform._rr_t_i64positive_e9bd5965(pg_catalog.json)','a20e8d733cb5400301fd9f3ff17ba09df547a6e8979930962dd2574a8c1045fd'),
        ('dayu_platform._rr_t_inlinerawrecordv1_8d8814b6(pg_catalog.json)','d579da05f1e82afaf11a3ae64e97c1271db655f21890bfd1feea6c537207ddd0'),
        ('dayu_platform._rr_t_instrumentpayloadv1_9de20aab(pg_catalog.json)','a97113c9318c604a9eb727db1f6e1da1695fa742ee0725fd541a6c5487e53377'),
        ('dayu_platform._rr_t_instrumentrecordv1_7150608d(pg_catalog.json)','e199c206b22b97c1c1084595c32824fb0d11f74c50f5868102d92b7550ddb17e'),
        ('dayu_platform._rr_t_instrumentselectionv1_46ccea60(pg_catalog.json)','75249232943d22b1194f93f3bbb844527d59c4e2c306ea10a3fac74ed24f17b9'),
        ('dayu_platform._rr_t_knowledgewindowv1_a9ed219d(pg_catalog.json)','6e5c61e80f247b8fe2ccf47094bdf47fafc6e204189df2bb7be3fbed2dae582f'),
        ('dayu_platform._rr_t_literal_absent_7d90f5d0(pg_catalog.json)','066fd2bee874e2a947f37f66112982c3cf35eddebbca23c4a2fb5b8b869de8a0'),
        ('dayu_platform._rr_t_literal_abstained_bcca1bae(pg_catalog.json)','9d3f329d62d7afaf189efda0c717af8924ad1222b0a664ac474c4de23b1a6704'),
        ('dayu_platform._rr_t_literal_age_gt_slo_or_boundary_ge_deadline_724501eb(pg_catalog.json)','4ce331529280e54ec78b8df97b7cda575518003aa44f12075220bf51fa7923b8'),
        ('dayu_platform._rr_t_literal_all_arm_and_shared_pool_af33d189(pg_catalog.json)','de2c90d8b40c66bf2d2fe24065f5b9880bc5fb8b26f1a92d15cf27ad67598a45'),
        ('dayu_platform._rr_t_literal_authenticated_closure_before_ordina_7563a374(pg_catalog.json)','b42651152c845456353d6361164d62f023feaf565c7bb5c8d5fe0cff20cb5e7b'),
        ('dayu_platform._rr_t_literal_authorized_simulation_root_1f9d7145(pg_catalog.json)','97940ba9bda243e585904023da3184a91e4246a97b7f7cd24b5966eafa1d7d17'),
        ('dayu_platform._rr_t_literal_boolean_063be30a(pg_catalog.json)','5375e33ad69521f391df3b3f9bbe904c14644fc05a9229bd7ff73aa10a057d4d'),
        ('dayu_platform._rr_t_literal_buy_upper_sell_lower_outward_ppm_ba_7de96660(pg_catalog.json)','8990f5a4669463669b824827558bb7dbe1066d24ec83f19cbe90306b9ecc0446'),
        ('dayu_platform._rr_t_literal_bytes_f7da30df(pg_catalog.json)','c82327a4997e239f8e18961432849b7750dc6ea44fe1fe7cf646dee6d93eeff9'),
        ('dayu_platform._rr_t_literal_calibration_metric_a952cfd5(pg_catalog.json)','7644908917095476ec2853cdd062cb6c065807d936e0d00ac853af30861b213c'),
        ('dayu_platform._rr_t_literal_code_only_in_fallback_state_history_e7f1e7ac(pg_catalog.json)','c1798e35ba841edafd54629f608d0a00eb5b037e98a48220b3b20b58ebffc720'),
        ('dayu_platform._rr_t_literal_cohort_rate_f0f781de(pg_catalog.json)','e8045263b5e2586d154a9dce87f59a796af5db6df3e39c695ffc32f2d152e529'),
        ('dayu_platform._rr_t_literal_complete_declared_evidence_sources_f00365af(pg_catalog.json)','36456137b73f733931ffc3b9efff72dcf5a14a76e891a29ee98300c7063c0fad'),
        ('dayu_platform._rr_t_literal_complete_unit_execution_limits_4d1e7af7(pg_catalog.json)','bd19545c29634947466199c858e910ae5398284e6854addf4a1207ffb2e84884'),
        ('dayu_platform._rr_t_literal_complete_unit_policy_manifest_efad2261(pg_catalog.json)','cb0cf370c17a43da9b06c1a61963326a562cc450070b5396d23ec5533bdf0c1c'),
        ('dayu_platform._rr_t_literal_contiguous_fill_ordinal_9d9c597e(pg_catalog.json)','61d1369ba6764b231c49897ab50b1625af9a6f25ce5fb4d6beb6121e43db5935'),
        ('dayu_platform._rr_t_literal_cost_set_total_minor_ff0bbfcb(pg_catalog.json)','9e6e6eab03dcd5e17dd4304a7b597214a4118fc031ba7a836cbcee28adc5679c'),
        ('dayu_platform._rr_t_literal_cumulative_affine_ceiling_v1_7a54e1c7(pg_catalog.json)','8d944a5ddbc921945ea69a3f37dbaed02232d67a659023460804e4e4af8b9272'),
        ('dayu_platform._rr_t_literal_date_e3d0c700(pg_catalog.json)','24d139aa82b804fa37f7d79297a712b274103ee29f91c0e164b5ad32b17ec6ae'),
        ('dayu_platform._rr_t_literal_e02_four_condition_complete_prefix__efa7a101(pg_catalog.json)','6e9be91a93cbbd40301e163ebfa71211c2b1d009c9662c3c0bcac3978f21fb5b'),
        ('dayu_platform._rr_t_literal_e03_full_source_treatment_v1_c19c3724(pg_catalog.json)','bb42ed0e62563575f5d241c71a9081f44807cedd6b866a6b7a09b61fb08871f5'),
        ('dayu_platform._rr_t_literal_enclosing_complete_strategy_weight__56b64146(pg_catalog.json)','0510715f5677e9f185e59f8e1ee68542b6c0a9d327383c9f131bb57847ad9c5e'),
        ('dayu_platform._rr_t_literal_field_61355b91(pg_catalog.json)','7d3d8404540f62e41ac06ea38a79c976889ea5bf9600ba4c968cee7f19614a48'),
        ('dayu_platform._rr_t_literal_first_availability_in_evaluation_re_e6179ad1(pg_catalog.json)','f5401128a8e40072ce33cbc523f6ead4eba3168e9db852c2990ad52552591dac'),
        ('dayu_platform._rr_t_literal_first_terminal_by_slo_and_deadline__1b200442(pg_catalog.json)','6b176a89911d64e53c49c52b806e8d70cf313c30a6de15a86e55e4bc253a5f93'),
        ('dayu_platform._rr_t_literal_frozen_reference_slippage_fixed_lot_bc4988ac(pg_catalog.json)','f68a03d38c1054a902cd766290409afab2714be10232123b699c2a2b28a8d0cc'),
        ('dayu_platform._rr_t_literal_i32_b7801823(pg_catalog.json)','7e24c755c726b484b57eb95ece9b527de8b085cfb4bda83dba108bceaad5f92c'),
        ('dayu_platform._rr_t_literal_i64_8df09476(pg_catalog.json)','7184bfef1c03fb4ffdd4bb153d6d80fdfaa5949e014336f52a68de9397f08a55'),
        ('dayu_platform._rr_t_literal_incident_input_ordinal_then_policy__84ce8a44(pg_catalog.json)','112d1abad1dbf8cfa75aae06e2ecd95ccb14399e04fee4c9ce5deec8da0041e2'),
        ('dayu_platform._rr_t_literal_index_4521ede5(pg_catalog.json)','299771ab11759cf587607f35a15872415065842f9b2c1ed3d435750b759ae3bb'),
        ('dayu_platform._rr_t_literal_inline_c9630a12(pg_catalog.json)','fe5cc364562ae6a1593f1dd7bb75efcbc779e04f8bd27b7ab62f0a59aad5d7da'),
        ('dayu_platform._rr_t_literal_investment_human_brief_policy_e9599246(pg_catalog.json)','5b01c24b01447e48bb603f8395fa87ff24f593be132b698053d1fc4e7b71e602'),
        ('dayu_platform._rr_t_literal_investment_nav_weight_programme_dec_15ccf457(pg_catalog.json)','25251c8aa66f6d1ce6bf38706e20b57dd03597a7f65d70ad529f5e0a1b1accd9'),
        ('dayu_platform._rr_t_literal_investment_risk_t1_fallback_policy_dc1c3be9(pg_catalog.json)','e19c74bfa15e269637d50a08256dba5703510c46c013427bf657bcd9684255d9'),
        ('dayu_platform._rr_t_literal_investment_shadow_settlement_contin_36786fc0(pg_catalog.json)','48d8e2346b2aa42dca397ec83a9af8f5328acdbbcea37e0e843103f4eb081542'),
        ('dayu_platform._rr_t_literal_lock_job_slot_effect_portfolio_per__3be7e2e6(pg_catalog.json)','b05dcd5603a5fbe96f8d6f0609e84df1ba0f2167c9b531ce6144a8563802a98f'),
        ('dayu_platform._rr_t_literal_max_zero_d2b4c3bc(pg_catalog.json)','d8de4d7a6bc667ebea2642de43b168213325d499e4ff0609af0b314a80b2df27'),
        ('dayu_platform._rr_t_literal_met_with_explicit_empty_proof_f60f94d4(pg_catalog.json)','5f7a9b0518a08de6ff5c9b30d47b85e8afffd8214c02b886a42fba62a895e9b6'),
        ('dayu_platform._rr_t_literal_nav_declared_weight_pending_aware_v_9eed6f41(pg_catalog.json)','5d686ef6c42f56747ba83fe29224b92579f3c6b5a5c3f502675f1d3b92a08948'),
        ('dayu_platform._rr_t_literal_next_open_market_date_earliest_open_a75095ac(pg_catalog.json)','32ba6c40d8854a9a8f07f6825afd069a3ae55a1f2ffc522b94dad2e18480a8d1'),
        ('dayu_platform._rr_t_literal_no_usable_result_76787f4b(pg_catalog.json)','42fb2d80195edd020b3dca5cb231fe6ea983e4210089034b9c50ae6612810a84'),
        ('dayu_platform._rr_t_literal_null_34df6a89(pg_catalog.json)','8545de115549371823d066c5697e118c3daad5a4700f8d6e6ee08623e4a694ef'),
        ('dayu_platform._rr_t_literal_numeric38_0_e9da347f(pg_catalog.json)','88ff4c9bb4f34fe5c5958eeea81fa3ecda102158e7bd1a7a325e48ae0a970f8e'),
        ('dayu_platform._rr_t_literal_numeric38_12_87fb9ad8(pg_catalog.json)','02d3cbd9b8ab8741acfc17b09a715aec8dba0539d3c040b16e15777f46a04620'),
        ('dayu_platform._rr_t_literal_original_available_at_b9fe221e(pg_catalog.json)','ab614460221906e4a12a06fbb2b7804ba7b3c29c851e8ab0f6760936f8e27909'),
        ('dayu_platform._rr_t_literal_outer_qp_mode_sent_invocations_only_9c7a4b64(pg_catalog.json)','5dbd9b44e7f7c786b1dd931aeaee9f24f84d6e69dd111490b7ad594b558303ec'),
        ('dayu_platform._rr_t_literal_output_rejected_f96dad29(pg_catalog.json)','694b3d16385656924536acaec3c3daeaf5496663981a13ae946e748b1fdfaf1a'),
        ('dayu_platform._rr_t_literal_paged_74ae98c1(pg_catalog.json)','7e126b2807d6b3406adb56a9f53dd295167fcd9271ed50f969667a89734a9f37'),
        ('dayu_platform._rr_t_literal_pair_mean_delta_ppm_0cc9b949(pg_catalog.json)','9258067a028b21ad32c94af0b6fec8d3f27520fd5fc6baec1e783365ecb003bc'),
        ('dayu_platform._rr_t_literal_portfolio_metric_8b64a8ae(pg_catalog.json)','d89a3bb0a484b13cfef384e52182bed4074575d34ee1c9faf2199bcd5f040b54'),
        ('dayu_platform._rr_t_literal_proposal_bounded_integer_resources__21eb2fc1(pg_catalog.json)','15be5c248defa158989074e264b621b9036c6bf76071e346fdc8d42b5bf582af'),
        ('dayu_platform._rr_t_literal_r21_v3_source_derived_own_nav_pendi_eb851ede(pg_catalog.json)','1831e7dcbe8937d2936c21cd2ab489240e49858238691e749dcaf02641ff32f4'),
        ('dayu_platform._rr_t_literal_realized_metric_ppm_ede67703(pg_catalog.json)','eb26da9bf0e8fb2028dfa9882f22d20a88500df5a030cb9724dff30c2ad184ef'),
        ('dayu_platform._rr_t_literal_review_required_40217d44(pg_catalog.json)','fa5450f593f13bb9e4226f7ffc384a6ea059e03d75735f69b0eb800c0557c9e0'),
        ('dayu_platform._rr_t_literal_same_evaluation_return_window_c2f578cf(pg_catalog.json)','a9c83448303219833e30ef0d7c42b42679e413c4a7bd9b82beb02ba2c2a6a783'),
        ('dayu_platform._rr_t_literal_sealed_05f8c6b8(pg_catalog.json)','4ce59eca929ef54702c923f56d91dc44a44ae84c46fe63654d3142ae603ed77e'),
        ('dayu_platform._rr_t_literal_selected_9b6d82b6(pg_catalog.json)','069eb6551cefba93e64c87b54dd906cd379e39634269162367fa7516b9ad691c'),
        ('dayu_platform._rr_t_literal_shadow_t1_settlement_efd90c85(pg_catalog.json)','ae6a455bef69b83612639d5cb69d4d5a85f31eca82a4f6b1e7d68a46e0f20cc3'),
        ('dayu_platform._rr_t_literal_single_b578574f(pg_catalog.json)','9efc0559384ed4b8c7108eb8cf1f32e4e585804819755e1a4dea72c2c0be4649'),
        ('dayu_platform._rr_t_literal_source_slice_5334983f(pg_catalog.json)','525381a8e80f51c449a1c9200289025222eaa42a8db03706c188d879c80a4a29'),
        ('dayu_platform._rr_t_literal_terminal_or_slo_expired_79dd97d1(pg_catalog.json)','02c01b70271e6b514c4564dd545856e7ebc8ffdced67cb4484e71f6a2362961e'),
        ('dayu_platform._rr_t_literal_text_utf8_69b2e84a(pg_catalog.json)','abf7e1f1bdd28dec4c8dc67dfc4d4359813757645614174cfaefcc30ed16de61'),
        ('dayu_platform._rr_t_literal_timestamptz_f1cbdfa4(pg_catalog.json)','35c00f4d45ceb34fc3259c8601ca0b75a017f7c04a591d72656761690c5a8411'),
        ('dayu_platform._rr_t_literal_toward_zero_0921d537(pg_catalog.json)','5904d6d94357e8d91cca4325a366c87647fdeff21e9ccd4eeccaecc45f686d01'),
        ('dayu_platform._rr_t_literal_tree_92ec9462(pg_catalog.json)','ffd4d6f46e834daa3d38237a1be910902eae526991d91732acb4bce6b76e8d6f'),
        ('dayu_platform._rr_t_literal_uuid_72225853(pg_catalog.json)','920808e83438473ea98f18891ff49d5fdfac10035c82f6df2d7340bd79ba5be4'),
        ('dayu_platform._rr_t_literalboolean_false_72d38173(pg_catalog.json)','c630c77dc6be8f58836d7f6e05e72e69913f2d7404e330c1a398f6035609811d'),
        ('dayu_platform._rr_t_literalboolean_true_2208afa4(pg_catalog.json)','ad80a9221fd6d8d2ae766cbab9d0706b1c4906d670f7716cae8466d29bfc017d'),
        ('dayu_platform._rr_t_literalinteger_0_7cf48b54(pg_catalog.json)','d4d4a33fc7a944132ac14cf8f7f0a51b7e75318a04c14ea7f516e4ad8c9fca49'),
        ('dayu_platform._rr_t_literalinteger_1_d381db59(pg_catalog.json)','7b4a9f186847a87e0da99129f9a11e8994109039c62fbb60980d66102d7603b5'),
        ('dayu_platform._rr_t_literalinteger_30_c5db5444(pg_catalog.json)','731aa5403752261aa4da4fd440839a87a66d5253837407e0eaed00180e315f1f'),
        ('dayu_platform._rr_t_literalinteger_3_78af9042(pg_catalog.json)','67ced733ddb9f6ff91550f58817fcc24eefa0d274324aeeac3c293f844c2724b'),
        ('dayu_platform._rr_t_literalinteger_900_2032e046(pg_catalog.json)','aacfb17c17bf1f65c502260a93e5a958822f17ba6bf5f402cb3398e2992ba1e3'),
        ('dayu_platform._rr_t_literalschema_investment_artifact_resource__8d98d185(pg_catalog.json)','ee2103b0f8d0d327123058353a902a5464b0c04669e01f3f88efcdd6c93a1cac'),
        ('dayu_platform._rr_t_literalschema_investment_artifact_resource__f8283dc9(pg_catalog.json)','66447985533b2ed4a0c37c60270f6ecfe7d48779b22a051ce0bb654eceacebf9'),
        ('dayu_platform._rr_t_literalschema_investment_authorized_shadow__b05a944f(pg_catalog.json)','8af0abcac394167dd79fe2b8e560ce5e8ba5d75a3e4ed418f0422acdd9eebea1'),
        ('dayu_platform._rr_t_literalschema_investment_shadow_funding_cas_069e812a(pg_catalog.json)','9ec297af257a32e91ec608926d974e475fb2021529cf5610e73aff81522e0c74'),
        ('dayu_platform._rr_t_literalschema_investment_shadow_funding_lot_beb122ef(pg_catalog.json)','33281599ea6fa97831e94490522f24076efc94fe6600c3339773626ebcc30e4e'),
        ('dayu_platform._rr_t_literalschema_investment_shadow_opening_cas_e8268388(pg_catalog.json)','cbc8beb0c1f3d1b047925e3cb7c21de7b2bccc387f86c5faa175005dcd0bd1b2'),
        ('dayu_platform._rr_t_literalschema_investment_shadow_opening_lot_7b89e50e(pg_catalog.json)','1f944babcf7fe031c2f692410266045cdd15492c80b8bbeb29fbdd3e192b3418'),
        ('dayu_platform._rr_t_marketdatev1_dd718a55(pg_catalog.json)','9e5597024d15bc3a58e839eb3da210a937ffe1699f8b0cfd946c16ee35c473cc'),
        ('dayu_platform._rr_t_marketpricepayloadv1_76565172(pg_catalog.json)','640bc9d38b9a2ce39c1688b5dc5992e9b904ee96b317725cc712606bef864e89'),
        ('dayu_platform._rr_t_native_tz_687b6823(pg_catalog.json)','583b52b7c9a9b791673983c95ae2a770e40a73a061d24a96a5a4c80a2bf698ee'),
        ('dayu_platform._rr_t_nonartifactsourceproofv1_333039ba(pg_catalog.json)','daf2dabff003ba80e050e0ba7cfdf947711b170e0e7056851ee8e4ed10c7ab86'),
        ('dayu_platform._rr_t_nonemptysequence_unitoutcomestatev1_0ca82cc7(pg_catalog.json)','4b710fd44018af9d94c5bb73f1b7350dce72a46d5226379a5e157a633452df83'),
        ('dayu_platform._rr_t_openingcashfactsv1_19a61a7f(pg_catalog.json)','e0d5da8bbdb00693e07c0eec3e79e59c66616943a3081944701d45533c0705b6'),
        ('dayu_platform._rr_t_openingcashv1_1839c020(pg_catalog.json)','2aa1083b618f0b5866ae006010baaf53afdcf96b3ee456d4371eb26924ee1503'),
        ('dayu_platform._rr_t_openinglotfactsv1_f23c0c0f(pg_catalog.json)','f590a61d26fe3cd9f6ba046dda5590b8cba53a6a49c544963c567be0c23fca1b'),
        ('dayu_platform._rr_t_openinglotv1_75acfc18(pg_catalog.json)','304cdb5b4336fb13ed7e704f7bdce8e258ba24c68bf113d772bee8f510ea7e1f'),
        ('dayu_platform._rr_t_openingpayloadv1_eb4d1f67(pg_catalog.json)','cb5604ee687abb18e9fd3bec16bd96a17ea9f2600921819f94a4d53a0dd0dcc8'),
        ('dayu_platform._rr_t_openingscopev1_1711a54f(pg_catalog.json)','beea635fa6d9249ad6b4b4476789f728493478576a3b35023aedfb5dd54156ee'),
        ('dayu_platform._rr_t_openingtransactionplanv1_1c11acbb(pg_catalog.json)','72841e4cd8033dfdf4c05edcce29a666d5bd77c7c6c86973582829138d0b76bb'),
        ('dayu_platform._rr_t_optional_i38nonnegative_0c38dabb(pg_catalog.json)','3594022389531a464a7216107a7a6cd11374df01022c505a21f6b7cc4f7ad475'),
        ('dayu_platform._rr_t_optional_instrumentselectionv1_7b5c184c(pg_catalog.json)','da406d4e0e3811207a16ec0cb61b64ff78d0beadc137e034106feaea7b287b04'),
        ('dayu_platform._rr_t_optional_quoteselectionv1_84e1958a(pg_catalog.json)','acfb9e116f6f1ef325a41204d839ab734874dbb173639ed2fc2cab76836a8b11'),
        ('dayu_platform._rr_t_optional_timestampv1_85267ab9(pg_catalog.json)','ae034c1fc8a391186a885572ded97c1a5670ceabdfc4d8aa7b56c24a4984df8a'),
        ('dayu_platform._rr_t_optional_uuid_68c69bd2(pg_catalog.json)','0caf8174a1d511ef2088b6823bee4a6b7fe1b198c5d689dcf8553d8e64524863'),
        ('dayu_platform._rr_t_ownerrecordv1_8175ccb1(pg_catalog.json)','42da3626002b1fe1e98cf3c2e95869c3f0be4df804f9c5415e389b116d70632a'),
        ('dayu_platform._rr_t_pagedlayoutv1_3c692232(pg_catalog.json)','ddab9d1206d9efc5dc47e8fe80de9c810881fd98a361676581be48d128a61a0a'),
        ('dayu_platform._rr_t_pagev1_4afde50b(pg_catalog.json)','909c8ff96d5dce6175dfbc99376d801cb7773db93943a45402c2b2bbac0c2112'),
        ('dayu_platform._rr_t_pairmeanselectorv1_199a7ed5(pg_catalog.json)','49913fdf09d324842bd2a58e494b350000f0d375e648876b6a10f208e53702ba'),
        ('dayu_platform._rr_t_payloadheaderv1_8ccd490c(pg_catalog.json)','58e4670ab5595c26c1d6dd50d057bc269f841cda6b9d076e3d1474500f763d44'),
        ('dayu_platform._rr_t_physicalcolumnv1_d244310c(pg_catalog.json)','5416ba12306765bd6008c7b60cd44b8ba88835b0598ef41eea33e43303e5e32c'),
        ('dayu_platform._rr_t_physicalrowv1_9ce56353(pg_catalog.json)','1d67c836797ce2838ccb6960ec92803ed1cf34e1d8dcaf9910ba6d3ecdb18e0a'),
        ('dayu_platform._rr_t_physicalvaluev1_e130ba70(pg_catalog.json)','49413dff7f4548bb7a04245d943aa6e74fb413d17403c333049dd533f2d24fbe'),
        ('dayu_platform._rr_t_portfoliometricselectorv1_b76ef53d(pg_catalog.json)','d0abb5ab8d461c984a25e5c10abec45155a5e00e314a9d5f84ba200426a94389'),
        ('dayu_platform._rr_t_ppm_f4856324(pg_catalog.json)','71fb0e0bf1817ad8e29ac3cb895bf5034d1ab20c46099de7093ce4533255852d'),
        ('dayu_platform._rr_t_profilebindingv1_9f03fa11(pg_catalog.json)','f5462dc96f754d112dcb67197d0c1e75e6e966867f4eeebd7bf1c96f6a0494e6'),
        ('dayu_platform._rr_t_profilelimitsv1_d13b83d4(pg_catalog.json)','7f7f397032335e4c061c000207701e154f06ec89db9dd2bcfb9a85003cf12676'),
        ('dayu_platform._rr_t_providercoveragev1_2bb65b6f(pg_catalog.json)','6cd97199796ece69d06710a3b50d34ec1eb78c9c3c70351a429fc16813cd0e98'),
        ('dayu_platform._rr_t_quantityunitv1_3bd67fcb(pg_catalog.json)','3c55282063ea892cfd1003273fa8feef344cb7eef3ba53b6e90ca0d2569233db'),
        ('dayu_platform._rr_t_quoteselectionv1_56413326(pg_catalog.json)','4e31e52420e6498bd90facf7f86b860d6f7161a952d4676495d54f80942a4803'),
        ('dayu_platform._rr_t_quotev1_8da3998b(pg_catalog.json)','1038d35ed6514d0b377fce6dbcbc10206ecb04ab3abb1388433fcd32da4d7cff'),
        ('dayu_platform._rr_t_ratev1_9a27ec45(pg_catalog.json)','9ee63528688fbbfd7c97c86ff328265c1b642b9762f747e48d93943b900f2a27'),
        ('dayu_platform._rr_t_rawrecordv1_631776db(pg_catalog.json)','8387ea8b2b9b958b76ad9c6100f4ca6d1f5364aeb27494a5ed9d0c8d17b87525'),
        ('dayu_platform._rr_t_recoveryslopolicyv1_e9198c9d(pg_catalog.json)','437868718d1cdb971642ec4e055c9bec8ad7337f04529e4d705eae5690221bed'),
        ('dayu_platform._rr_t_resourcelayoutv1_9633131a(pg_catalog.json)','66165179b2211f6edd569e8aa90f4a0f4260ccc8bf7a72b463b2aea96b6f340e'),
        ('dayu_platform._rr_t_resourceobjectv1_9fb9c1a2(pg_catalog.json)','7cb8197dd3ca85d2831ec3934501f79c46306e16af28c35e92000ffd2e66cd09'),
        ('dayu_platform._rr_t_resourcereferencev1_c6ed2fce(pg_catalog.json)','1edfdbb221284141d1ac339c98da0377152affafdfd38efa640860aa12860c8a'),
        ('dayu_platform._rr_t_riskt1fallbackpolicybodyv1_c3f12b2f(pg_catalog.json)','9e5d022493bc94f48d9d45d6b89b0873cbd75788d52b65628e9fef40fc8f454c'),
        ('dayu_platform._rr_t_schemafieldidentifierv1_690950df(pg_catalog.json)','010b959a2d6f7b99b1631d2037768f97978f2c6541b760612b3736284a768a12'),
        ('dayu_platform._rr_t_schemaname_a68fa315(pg_catalog.json)','7a63e1e5e252ddac060adf6f28f0c382f1845d86cec6d511990ef8d5af625f0d'),
        ('dayu_platform._rr_t_schemav1_7cd1e923(pg_catalog.json)','76085db329d3282d2c23547d9aef1ec3b06187c58c012b51e3c4d7e38dc7d425'),
        ('dayu_platform._rr_t_scopesecurityv1_6ebe6d61(pg_catalog.json)','f53a52674644b975c61d42ccdc7f37cf9ee66d7677206ebce8166c34daad0c0d'),
        ('dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(pg_catalog.json)','8e23f96917fd1da1a72c7717461e23fdf7fc6dfabcf0d34be52bcd736ad58844'),
        ('dayu_platform._rr_t_selectedlotv1_0b84097e(pg_catalog.json)','92db29acb7b414c84c30e5269f2104809351b6504c2848daa9f0c1d71f3aca6c'),
        ('dayu_platform._rr_t_selllotselectionv1_3501c0b7(pg_catalog.json)','4df8194ce989d0dd4f646492d90ceb42ff17422459557fc116772550091ddf00'),
        ('dayu_platform._rr_t_sequence_actioncoveragev1_3d9b4592(pg_catalog.json)','3aef8de08cfde8d996934cbc1c12843e3bc2fcef6b9edaf98b7b208f0d0e18b3'),
        ('dayu_platform._rr_t_sequence_artifactsourcev1_e6339a5a(pg_catalog.json)','3ced40ed1b63df26ab7fbd25e42a6c8572f7c502dfd734c285668700d2016016'),
        ('dayu_platform._rr_t_sequence_baselineunitv1_e761be8c(pg_catalog.json)','d682f040a2cd01745b2a9781a8340b53f580b729deef025c85614bdb8d8686df'),
        ('dayu_platform._rr_t_sequence_briefthresholdrulev1_50443a6d(pg_catalog.json)','7c764ac0e7e1167388c0d6d13abf7cc57708f7f3c53c68062195a5d7da383d9c'),
        ('dayu_platform._rr_t_sequence_calendarsessionv1_72ccba3e(pg_catalog.json)','47a7fb4dfa17a0e8d6379d38542d667865b620d95592dcb8083f44aea12089bb'),
        ('dayu_platform._rr_t_sequence_corporateactionv1_78a429eb(pg_catalog.json)','5c1c7f78bec5ac28ac86a15dc4290f0bef7a5c2406e78b96eee93b9eec7a8f87'),
        ('dayu_platform._rr_t_sequence_economiccommitv1_7bebfd9e(pg_catalog.json)','d4636c21f1a85630455d1f05fd03f67717e6cc00d693ea5ed35eb84c174029ba'),
        ('dayu_platform._rr_t_sequence_externalgatecodev1_ab646507(pg_catalog.json)','030e825c8355c3ce52743d9b773fbfe67f12a7684855656c4f9679ec3e25c39b'),
        ('dayu_platform._rr_t_sequence_feecomponentv1_a5646a47(pg_catalog.json)','1ad7c2abf0083cf7d40fdabda7df6a0a135f175c09eb565e5a0e98ab4b15819c'),
        ('dayu_platform._rr_t_sequence_fundingcashv1_e3f07434(pg_catalog.json)','0ed1ac569b20c3a25c6de23bbbd29561ddd7db7fdff7b5589c20504c26804e7c'),
        ('dayu_platform._rr_t_sequence_fundingdeclaredcashv1_e6de963b(pg_catalog.json)','7fb6e2ebd77fc18ba113a27e05f1fb7a187209c1f433a396290d70cdebbc4657'),
        ('dayu_platform._rr_t_sequence_fundingdeclaredlotv1_e155a350(pg_catalog.json)','d8bffe9ba056fa915531f46a85ae98d820c40475a9fcaf9fb9d58bf38227b5d8'),
        ('dayu_platform._rr_t_sequence_fundinglotv1_17efc18e(pg_catalog.json)','73d8da6374068b492de2580a705cbce97befee396b41ebfe6aae7c8ea30e70ef'),
        ('dayu_platform._rr_t_sequence_i64nonnegative_4741db4b(pg_catalog.json)','2e4f39aae92da72eb08054acb5c44908ef3f81a692a6eb8ad7cf9dfefdb7f1f8'),
        ('dayu_platform._rr_t_sequence_instrumentrecordv1_15414b98(pg_catalog.json)','f000cf002a355f4fb6fbb91ba8ac25edae44067d40a857d8d341c1aa22702ef4'),
        ('dayu_platform._rr_t_sequence_instrumentselectionv1_b295216e(pg_catalog.json)','ef69770105d9fdf4a5193d4d51cdc4817b4b86ab434158fa31be9a34c4705c80'),
        ('dayu_platform._rr_t_sequence_nonartifactsourceproofv1_3ad643f2(pg_catalog.json)','ca8209d358ed5109714a7a537dc1110d270b2db1319b6896bb6a81fb854ad67d'),
        ('dayu_platform._rr_t_sequence_openingcashv1_927fa555(pg_catalog.json)','5e26f76c23489cc9e28c02a5f87fdaba82f3dd567aefb2b54fc531350fbd5133'),
        ('dayu_platform._rr_t_sequence_openinglotv1_736c9791(pg_catalog.json)','8aeb234e7f8b642874c2e9492c50b5d355af9c3c143622cac946812d34deda4e'),
        ('dayu_platform._rr_t_sequence_ownerrecordv1_74307ece(pg_catalog.json)','cfd2c6e7aa7423df5ee69f986dac03e04df66d45478e772842df673c5357307b'),
        ('dayu_platform._rr_t_sequence_pagev1_9755da84(pg_catalog.json)','bf00a686fafa5f2a15bef712eaef8d19e6d83227b9992854b6063b1e7a3bcaeb'),
        ('dayu_platform._rr_t_sequence_physicalcolumnv1_283a89d6(pg_catalog.json)','67146518ebaa745d765a691e91c1b87882c317b80355e9ea9819bbf09944fd5e'),
        ('dayu_platform._rr_t_sequence_physicalrowv1_b449a5f1(pg_catalog.json)','7d1c1747df9a5cbfdba734f0bfa4df609c725038d67c91aede45de8c3f0b7866'),
        ('dayu_platform._rr_t_sequence_profilelimitsv1_efbaaac4(pg_catalog.json)','f9303ab67373faa7c85967f9c0f9540cec5ba9f58d94e841edc5fa504ac11d9a'),
        ('dayu_platform._rr_t_sequence_quoteselectionv1_96560c87(pg_catalog.json)','d09f764fed54aeed57f7f5f48bc3e69eeb5bb2850c3694b1a9f6ef6a77c83f27'),
        ('dayu_platform._rr_t_sequence_quotev1_7e10a675(pg_catalog.json)','181849889bc92a4df62146e33fcc3582a733122bb795b4f4875799a23a0e37a9'),
        ('dayu_platform._rr_t_sequence_rawrecordv1_35bb5550(pg_catalog.json)','18e260c0b20c222e16c152982a0c313da8056fdb41eddaf141fe45397f758538'),
        ('dayu_platform._rr_t_sequence_scopesecurityv1_8e6ce5b3(pg_catalog.json)','ac46aec57deaa66ee771f470433dbfa260b0ade276590a881b9db4abf6b6ba4c'),
        ('dayu_platform._rr_t_sequence_sourcerecordv1_4dcae15c(pg_catalog.json)','ff3f0a144a8dbe73cf99542cdf656e96603d2ad13b7390cae3a115e977f91117'),
        ('dayu_platform._rr_t_sequence_timerangev1_c108a901(pg_catalog.json)','59a8c7f770aca4a10371161b50ee35708ef2cdde3d62d63db3151f5e910aa263'),
        ('dayu_platform._rr_t_sequence_treechildv1_c4fcbd97(pg_catalog.json)','a00f56ba5f00bcd6f63114b59402ef1ad70428d46dd53532db2fa38496328e03'),
        ('dayu_platform._rr_t_sequence_unitpolicyv1_126808dc(pg_catalog.json)','1343cc508d9528b2c8ba3ad344d8963c163e001fa816fd9a5b0859800fd23ba7'),
        ('dayu_platform._rr_t_sequence_weightentryv1_8aaa7c0d(pg_catalog.json)','e67a3e9503629f4ccbe0c99e042b32d855267781adf17762c382b22ac37d06e5'),
        ('dayu_platform._rr_t_sequence_wholerowsetv1_16b70f4d(pg_catalog.json)','df268bf384ed892e8163974ade70cf5ed99afda0680b8b7d24d8dde80ff25ead'),
        ('dayu_platform._rr_t_settlementcontinuationpolicyv1_8e6d7707(pg_catalog.json)','a0b62502d0b84738673209fa7b7d485676a485d17175443336388a55c694305a'),
        ('dayu_platform._rr_t_shadowenvelopev1_02676dd4(pg_catalog.json)','b8cd2d3a5085d9524c23623b671c2fea2e1cddb5df6d945fc3c6cafa3d6779a9'),
        ('dayu_platform._rr_t_shadowfillpolicyv1_9cd9e805(pg_catalog.json)','689789cb33c0a19053184e82b79a6a1a1dd097dea311393f483f01b2a439956c'),
        ('dayu_platform._rr_t_singlelayoutv1_d141aec0(pg_catalog.json)','3369d16d82c5c811e1cebc9af8c0e82258286c7f0041b7260f7ab6aa92089103'),
        ('dayu_platform._rr_t_sourcedisclosurepayloadv1_df0a756c(pg_catalog.json)','0963abb7112a098849a7978e636e1f6f76d3f7e4d7bb85db4fbe0bfff9489d2d'),
        ('dayu_platform._rr_t_sourcepathelementv1_7ebbde5e(pg_catalog.json)','2f4c4d8fa4cabf4cabe3476a37e40b7b2a8d2ab43d4a9354f2c61fd8e1763b20'),
        ('dayu_platform._rr_t_sourcepathfieldv1_308a3aea(pg_catalog.json)','26bcb0389141a4a6a08036f32395102277f5799774102d72d90a0341eee6e856'),
        ('dayu_platform._rr_t_sourcepathindexv1_e212988b(pg_catalog.json)','9d82c5a4df3d978449d75934c9e38a534b5d89fe17671f096bf7d37368268a9c'),
        ('dayu_platform._rr_t_sourcerecordv1_1aa24c83(pg_catalog.json)','ba65609d606d95a6f9aa94d58f711e18e7b1c74cb8d2fb7b92f5baf4d16012e2'),
        ('dayu_platform._rr_t_sourceslicerawrecordv1_56ebf0c1(pg_catalog.json)','bb172c48115224303cdd61297f3d15991be62edd635217f1045af6459332a017'),
        ('dayu_platform._rr_t_strategydeclarationbodyv1_696330f5(pg_catalog.json)','a365119862c2c67f34b47f7b690633ecd2f410da4fb4bdf6f86e74460c1f9124'),
        ('dayu_platform._rr_t_strategyprogrammev1_5910048c(pg_catalog.json)','19a75ab6654a20d7ba4b6ac6f34e0819b3c2aa6b5ef72da3de3f4652e3ce5bb1'),
        ('dayu_platform._rr_t_strategyweightpayloadv1_bc6ce0cb(pg_catalog.json)','0129206045517cbd266a42f7a19d4d3fd1cd1938bf9d036dca0d9c3ea43c9953'),
        ('dayu_platform._rr_t_strictboolean_5f6d38f1(pg_catalog.json)','04b9fc112e93aca66281e0297436718cb1864c83269a5c32a40b02beabb13f29'),
        ('dayu_platform._rr_t_thresholdscalarv1_5ea199c6(pg_catalog.json)','6cb7b121b1d9defe90a661a26450960c5341d742d487c978d648fe7bcf760424'),
        ('dayu_platform._rr_t_timerangev1_94534251(pg_catalog.json)','ab5dc1d90e8597fb923449b78923bff670ce8211dce8ca8112028ffadbad3adc'),
        ('dayu_platform._rr_t_timestampv1_4a121f84(pg_catalog.json)','2c4a57958d33c4079e1c51a9ce23e8fafdae87a7b2c144e2d668b85d9a079e6f'),
        ('dayu_platform._rr_t_treatmentpolicyv1_f6f0b7aa(pg_catalog.json)','b59751c21d5e7093c29a96598e75c0445436a6f552422e90772bfff2bf78a6e1'),
        ('dayu_platform._rr_t_treebranchv1_e417c469(pg_catalog.json)','d790d8dab3ef61d7ea3ce95084884a9a0cb478d9272809f6462829431447bc96'),
        ('dayu_platform._rr_t_treechildv1_bdfa1648(pg_catalog.json)','f48cf92927240398f10c0c57c0fcddbd4b9969f51f70517191cdb5d722f74444'),
        ('dayu_platform._rr_t_treelayoutv1_e1c7b72c(pg_catalog.json)','f166b6c1f440b8c36e5df785a0d051354463fb5224c4a3e667e4a2792f124c58'),
        ('dayu_platform._rr_t_unitexecutionlimitsv1_c827c97c(pg_catalog.json)','3ff41bbbd2339cc7217cef88fff324cbc24f1b600ea8e62a632e40b92285461d'),
        ('dayu_platform._rr_t_unitoutcomestatev1_a05bce19(pg_catalog.json)','44b24da82bb7370217516a40147425a637327883f19a311b2bb30e8a1ae55e9b'),
        ('dayu_platform._rr_t_unitpolicymanifestpayloadv1_14b42c5a(pg_catalog.json)','093d39ca0e13886e147c809812dfb4dcfef9f682000a110eac26dcbdc1d5092f'),
        ('dayu_platform._rr_t_unitpolicyv1_6cc2d551(pg_catalog.json)','a71d09e8a86359dd65c2c7a10e35d6f40b693dc8fb01cf620d35882646b72b52'),
        ('dayu_platform._rr_t_uuid_2a898bc9(pg_catalog.json)','1620a5d664337918ca605be86a134b1ca3b4778829a4890a065db585dac8ea78'),
        ('dayu_platform._rr_t_w01securitylexeme_f9b1c441(pg_catalog.json)','953bf1073558d7d50eee52a9a901372e864fe812af67e7d000c636c0c0f38129'),
        ('dayu_platform._rr_t_weightentryv1_4a59e019(pg_catalog.json)','42bc1b502034234407bd2bc4523c17fc1965beda0c434522cbc14eb3a25b4e3f'),
        ('dayu_platform._rr_t_wholerowsetv1_49baee82(pg_catalog.json)','072f193991344a3de3c0e5714185f188d64fb6473d1008056fc0d87ea8aff017'),
        ('dayu_platform._rr_t_wholesourcesetv1_78b63a72(pg_catalog.json)','8188c4b3766e497c54266d7ac7a0a3af84040973bdb0f0253df7e9e271f5e4ce'),
        ('dayu_platform._rr_t_windowv1_9c0e1e07(pg_catalog.json)','113da9bff898687c49bc1f235f6397562b19e303b78add2e7961e93c55dace82'),
        ('dayu_platform.artifact_pg_retained_bytes_v1(pg_catalog.json,pg_catalog._json,pg_catalog._json,pg_catalog.json,pg_catalog.int8,pg_catalog._json,pg_catalog._json,pg_catalog.int4,pg_catalog._json,pg_catalog._json,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8)','a201ee33db4943d49951b0b9f36152d0d7d9c9569bb82c89db0b2da48b6bc69c'),
        ('dayu_platform.assert_ledger_posting_typed_shape_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.int4)','850407bb6f538b32f3e73ff7ff3b86f3926a1e94f936e083445e862775783aa5'),
        ('dayu_platform.binding_pg_retained_source_v1(pg_catalog.json,pg_catalog.text,pg_catalog.int8)','b283526575bd6b4c4ea43b0ac4267d26c995f11e900a7030a35345d496479937'),
        ('dayu_platform.c9_native_date_json_v1(pg_catalog.date)','5681a86949ccc2b47a5d4187fe7964af8278658dda66b0bab3ef5d93a671241c'),
        ('dayu_platform.check_pg_retained_mirror_publication_v1(pg_catalog.json,pg_catalog.json)','4df63a75eee6c815cc9ac8fa28a0b113c4640988ef059b8f88d190bde8e3ef61'),
        ('dayu_platform.check_pg_retained_nested_closed_document_v1(pg_catalog.json,pg_catalog.json)','e18212176694291a0121bdc6e870b48a1ff337b61dab131de5b8029e6d5d1285'),
        ('dayu_platform.check_pg_retained_original_receipt_v1(pg_catalog.json)','31b1572cb61cde78897aaed8ab390d2662c7174634284602e3f77b719d0af87f'),
        ('dayu_platform.check_pg_retained_whole_source_set_v1(pg_catalog.json,pg_catalog.uuid,pg_catalog.json,pg_catalog._json)','2caa23426b24fbaa32a3e4a5086bbea256bcd88d32ba1e64c853df0b65d1e2ad'),
        ('dayu_platform.context_pg_retained_receipt_v1(pg_catalog.json)','17773c204f5232ef3bc39c21a9b231b37552221ae26045ca5852e74ba5963c85'),
        ('dayu_platform.count_pg_retained_json_nodes_v1(pg_catalog.json,pg_catalog.int4)','4e4b2c2dfd6a7d10318021fc20041ee1202625023fe83fd5ec863b2908aaa9de'),
        ('dayu_platform.count_pg_retained_nested_payload_nodes_v1(pg_catalog.json,pg_catalog.json)','9c0c3b24ea3e5c847a2405b6643ab1062ccfc6f4802467bc938a471b90874702'),
        ('dayu_platform.decode_pg_retained_canonical_base64_v1(pg_catalog.text)','77cf3e0bf2f2aa452245f1a5f54b8b8997a4fc71853977dfeb05ddc8dd8566d6'),
        ('dayu_platform.decode_pg_retained_inline_snapshot_v1(pg_catalog.text)','169bf2391e4a9d4f0bb8987e6948ed0bfda01a50a3c376b5edd9726405d2ef3e'),
        ('dayu_platform.edge_pg_retained_object_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json,pg_catalog.text,pg_catalog._json,pg_catalog.int8,pg_catalog._json,pg_catalog._json,pg_catalog._json,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8)','7c10632c5b80aaec18e10fcdb9e9747d94e8211037233fc105fec3895c0f1e45'),
        ('dayu_platform.fee_component_json_v1(pg_catalog.json)','e8ba262dd6994a2b90ee26f782098ad31dad6aba3fff93a2eec7fc940f4e183b'),
        ('dayu_platform.fee_cumulative_v1(dayu_platform.quant_policy_snapshots,pg_catalog.text,pg_catalog.numeric,pg_catalog.numeric)','f97a80b50de490fe33d3577c2876e6749a5a99d481e060672fc57451e1c4b726'),
        ('dayu_platform.fee_currency_unit_json_v1(pg_catalog.json)','c01710a700ca9aa84036b21e36ea2696f2b05e2895cf23310ce7e681b43976ad'),
        ('dayu_platform.fee_h_json_v1(pg_catalog.bpchar)','6973b824cea9ce548dbd76fac741b2e31ee6d38b7af2e1d23389c5b96f65cbbc'),
        ('dayu_platform.fee_i32_json_v1(pg_catalog.int4)','872faba2bc5e28b48d58bc18eac151406b4650099955cc98517a6c7ce46059e5'),
        ('dayu_platform.fee_i38_lexeme_v1(pg_catalog.json)','de2ec63584e8d226914647665b6998e47426a6e7da9f97111752c14bd9fc4828'),
        ('dayu_platform.fee_i64_json_v1(pg_catalog.int8)','c560dac1fabc921490bc231901ec0f2026180319a66a76237f8094058e0083fa'),
        ('dayu_platform.fee_leaf_json_v1(dayu_platform.shadow_fee_accruals,dayu_platform.shadow_fills,dayu_platform.quant_policy_snapshots)','6ff32d1b0fd8c558b788b8d1356e5d5523f6d034f1dae33c790cafa9c47568b7'),
        ('dayu_platform.fee_leaf_sha256_v1(dayu_platform.shadow_fee_accruals,dayu_platform.shadow_fills,dayu_platform.quant_policy_snapshots)','6e981ad5f1123bf982b329c16d8232cc555839b28fb2742edbbc36af8c4a6536'),
        ('dayu_platform.fee_m_json_v1(pg_catalog.numeric)','4b40926d30aa50b064ba671bf9275907e03f69f951f077b93d518a28b8bce102'),
        ('dayu_platform.fee_order_exact_v1(dayu_platform.shadow_orders)','08dc877ffeea2bee2fc50664ae17cfd244adebc2967c3637974cb964c81e4c48'),
        ('dayu_platform.fee_policy_projection_json_v1(dayu_platform.quant_policy_snapshots)','fca3a29d898afdd16d54e4b12252f17a1f106a0435ad53bd6575013244ce2586'),
        ('dayu_platform.fee_positive_population_exact_v1(dayu_platform.shadow_fee_accruals,dayu_platform.shadow_fills,dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots)','8acbbe4f99f946688a40609dcc9d7a35a163a445f7e762b310851fb1a920de36'),
        ('dayu_platform.fee_rate_json_v1(pg_catalog.json)','3a5adc267da075e003c16cfb816886e6247174881383c4e76dc105159e5ccd30'),
        ('dayu_platform.fee_schedule_json_v1(pg_catalog.json)','e704f9a3d625ff8f2bf8562138f27ef39bc9863d2a31560742b1ed9282174b41'),
        ('dayu_platform.fee_text_json_v1(pg_catalog.text)','2473948e3957463d5e9b45f4f81bffb83b2f1fdfeaf138a153fddefb0a5251f8'),
        ('dayu_platform.fee_timestamp_json_v1(pg_catalog.timestamptz)','40cbc0e167df622849fa1377abe4525386f204502a05f4d3b612e662238e9089'),
        ('dayu_platform.fee_unit_policy_identity_json_v1(pg_catalog.json)','7d0c73d33ff1dc5207b8254f039ec44984cf132c3f5cf41f43080da93e2abdd1'),
        ('dayu_platform.fee_uuid_json_v1(pg_catalog.uuid)','0ac9589f6216c4ddbf4ff59bcec8e84379f0e60f7a9111e50dccbfd238544178'),
        ('dayu_platform.find_pg_retained_source_row_v1(pg_catalog.json,pg_catalog._json)','4c3d364ba2400680de91c3fb25627713643b3110ed8a830f0304d87d380ff90f'),
        ('dayu_platform.firstunique_pg_retained_roster_v1(pg_catalog._json)','86d879f8d9fbe01178717507a816985bbd18d22a54c0122a7a3675a50992bb40'),
        ('dayu_platform.hash_pg_retained_candidate_business_content_v1(pg_catalog.json,pg_catalog.json,pg_catalog.text,pg_catalog.json,pg_catalog._json)','b3c2f1cd47045e1e668b0d38c9d060f20682f6660cdbf39fb7a1bdaa8c46861c'),
        ('dayu_platform.intrinsic_pg_retained_source_v1(pg_catalog.json)','225a6323c71f332bb8028d39f5b25d9e522cb42dd81ebee855bc112290736186'),
        ('dayu_platform.knowledge_bpchar_json_v1(pg_catalog.bpchar)','19fb8ffcd41935ed1c574121fedb64481a95ef4ec3a37d66dbde8fd53fc841e8'),
        ('dayu_platform.knowledge_bytea_json_v1(pg_catalog.bytea)','99ba855da1c02c39939ce4e446ea50358fa34e0c9847985e47b34c114cae8da4'),
        ('dayu_platform.knowledge_int4_json_v1(pg_catalog.int4)','0f1d24762e1fe6ac105cdea6c72335526704345be6cdd37e2daed5c9bddcb592'),
        ('dayu_platform.knowledge_int8_json_v1(pg_catalog.int8)','db309db4ede5f4381d442a3b233a145dd4ea6f5c0c537fe85fb6c9aef75e07b6'),
        ('dayu_platform.knowledge_numeric_json_v1(pg_catalog.numeric)','7b8884eece66ae930a9a5b2706fc02f4d80af6c8f2193bf75df84ba3f2e443b8'),
        ('dayu_platform.knowledge_q075_content_json_v1(dayu_platform.shadow_settlement_obligation_events)','f0c93d4363125a8c775b000b86843e12fb1189d6fee04a77d42d718a13fb5a08'),
        ('dayu_platform.knowledge_settlement_commit_preimage_v1(dayu_platform.settlement_knowledge_heads,dayu_platform.settlement_knowledge_commits,dayu_platform.shadow_settlement_obligation_events)','50ffe5a6d16ba69a63f18df5a668a60ee151a41adb97d4f0dab3bcc5753e47e0'),
        ('dayu_platform.knowledge_settlement_content_preimage_v1(dayu_platform.shadow_settlement_obligation_events)','7b8ea341a0902c94363572f0a343c1ef03438cf611711a0b68ba435272eb6504'),
        ('dayu_platform.knowledge_settlement_genesis_commit_preimage_v1(dayu_platform.settlement_knowledge_heads)','b7c68b75f0ea145218134c21a99179d5c8761f9fb80b5dc1444de1b5cec29444'),
        ('dayu_platform.knowledge_settlement_genesis_root_preimage_v1(dayu_platform.settlement_knowledge_heads)','5d1872145e2c54197041309968ae1284f390696c82ea5b5ccf53e832e6a3e16a'),
        ('dayu_platform.knowledge_settlement_manifest_preimage_v1(dayu_platform.settlement_knowledge_heads,dayu_platform.settlement_knowledge_commits,dayu_platform.shadow_settlement_obligation_events)','c581571e565d8becc10d5ec7f15ea9d257817a0a1aa9abf1fa39c444957ec2be'),
        ('dayu_platform.knowledge_text_json_v1(pg_catalog.text)','e9ffeb587231af20d964ad2c529745d53fce0b2dddcd3b977714414f943e2213'),
        ('dayu_platform.knowledge_timestamp_json_v1(pg_catalog.timestamptz)','85d01a42fec05dd0e168003f576ffa56cae39cac6c4ff6d96aef8f196e4320f8'),
        ('dayu_platform.object_pg_retained_snapshot_bytes_v1(pg_catalog.json,pg_catalog._json)','1ce310840b2229426fdeec4c5521adb0895410299fc6287d6ea287559808968f'),
        ('dayu_platform.profile_pg_retained_target_v1(pg_catalog.json)','c4868280055bf502ff1169f776c6fc73966a4c2c87d9fbb0099fd27b736351e9'),
        ('dayu_platform.quote_pg_retained_canonical_string_v1(pg_catalog.text)','e268c7075cb5b5b1b011f89b6d8b5650421f7325e85d3d75c2ad7008c5c9a6ff'),
        ('dayu_platform.reference_pg_retained_bytes_v1(pg_catalog.json,pg_catalog.json,pg_catalog._json,pg_catalog._json,pg_catalog.json,pg_catalog.int8,pg_catalog._json,pg_catalog.int4,pg_catalog._json,pg_catalog._json,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8)','65bbcae8a6ca2d47b94f76005bfda0a4f6c0b1e9d80659f04d339f6d0a35958e'),
        ('dayu_platform.sha1_pg_retained_uuid_name_v1(pg_catalog.bytea)','fce6ec6de7de16fd4799ab83bc2de0b9bbffab3d75ca0e77c1c81d1b11af5b6a'),
        ('dayu_platform.sources_pg_retained_baseline_input_snapshot_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','64b622ebc366ce68a56e21dc5b55d063395abab94b08572e90693e6316812afa'),
        ('dayu_platform.sources_pg_retained_business_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','eea6690d106e4ad981efbf26d355c6fc7faad5e996871af4d48969247e1e3d88'),
        ('dayu_platform.sources_pg_retained_calendar_input_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','837cf71db429d1f94f53b942129c496e639cf1ea2cd7eac1a83762b6a65c84ed'),
        ('dayu_platform.sources_pg_retained_corporate_action_input_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','27404f8324a2aee689b1d960f5990b59d82d7e174bffde6b4dd9b4d1ebd1063b'),
        ('dayu_platform.sources_pg_retained_data_snapshot_manifest_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','626bdc1fb4b47203e83c4e0f21acf87fe93f7f002a105562e27da2a8e8491817'),
        ('dayu_platform.sources_pg_retained_execution_policy_input_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','63eddc80546b62edace1b38cec8f998abfd046565045ec7f2cf84c4f4813eace'),
        ('dayu_platform.sources_pg_retained_execution_unit_policy_manifest_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','004e8399cd2b81fcd3101fa3a08d373c166269a368b9ec865f2ca0ea632583d1'),
        ('dayu_platform.sources_pg_retained_instrument_input_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','1adcea07bbfca3401f2715e7d9b708577a3b38cd351c1ee84a2e35919bad808f'),
        ('dayu_platform.sources_pg_retained_market_price_input_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','e11e4dd081b52a7af96f702db045c8910d9587a8e0c445a1c35545a62f1e2674'),
        ('dayu_platform.sources_pg_retained_own_economic_capture_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','1310e50fcab41c055111b91dab999454862b86653771b42264560f54a447fe33'),
        ('dayu_platform.sources_pg_retained_shadow_funding_snapshot_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','dcf4d4848dc3f1a02c2fd5ceaebba3af692664216567e7d2ec69f3b9cd717b5d'),
        ('dayu_platform.sources_pg_retained_shadow_opening_manifest_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','06ca549a10e6dc069838db6fd143366cf5d27c833b4af948ec61b968f44ffebb'),
        ('dayu_platform.sources_pg_retained_source_disclosure_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','f2ac2272840a228b634809dda822a3357c14b074f322a249143a5d856ecb3951'),
        ('dayu_platform.sources_pg_retained_strategy_weight_source_v1(pg_catalog.json,pg_catalog.json,pg_catalog.json)','acdf6066368c1ce4ca82ad4b1a719cad1a28416e052d1343de71ee2f003e0e9c'),
        ('dayu_platform.tree_pg_retained_node_v1(pg_catalog.json,pg_catalog.json,pg_catalog.text,pg_catalog._json,pg_catalog._json,pg_catalog._json,pg_catalog.json,pg_catalog.int8,pg_catalog._json,pg_catalog._json,pg_catalog.int4,pg_catalog._json,pg_catalog._json,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8,pg_catalog.int8)','6584c4181dbc56130010057c38aced38d184f60b4d7634b3fccd980eb0b7f46f'),
        ('dayu_platform.uuid_pg_retained_binding_v1(pg_catalog.uuid,pg_catalog.json)','8f6cd443abaf50928e2a544d9b024954056e09009526102f8bd2ed3fcd1f0654'),
        ('dayu_platform.uuid_pg_retained_object_v1(pg_catalog.uuid,pg_catalog.json,pg_catalog.json)','c0598464cd0ec4986b80db13f769939e0163fa8f72d377cc483460c77ce1f12b'),
        ('dayu_platform.uuid_pg_retained_raw_carrier_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.text,pg_catalog.json)','e3d9fe10aae37925b5e8009ec8eab8ab002645b4f466241407f7669ad2a062ba'),
        ('dayu_platform.uuid_pg_retained_tree_carrier_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.text,pg_catalog.json)','6a6e5360e7d731b0eee9a371e7457b6857fcaf0bdf8eca2537c736acf1405864'),
        ('dayu_shadow_execution._advance_buy_fill_checkpoint_v1(dayu_platform.execution_effect_bundles,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_fills,dayu_platform.shadow_settlement_obligations)','d294511b9286e1d975ea264396fac1819744cbe6a080fa5cda5f4db5a3951b4d'),
        ('dayu_shadow_execution._assert_buy_fill_transition_parents_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills)','491e8a798ef725dd91fa772942979b433cd903956d092f85dfe2001dadb10a30'),
        ('dayu_shadow_execution._assert_deployed_buy_producer_v1(pg_catalog.uuid,pg_catalog.uuid)','4c0a5e4aca2d6199bc5cf7fbe0ec1af4fd8bc4f0fadb4c26958ca4e86a402821'),
        ('dayu_shadow_execution._bind_buy_fill_native_leaves_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,dayu_platform.shadow_position_lots)','35694f03020099c398ca00d30897388b88bfdce9dcf421c947ed4a0379f85400'),
        ('dayu_shadow_execution._bind_buy_fill_t1_detached_v1(pg_catalog.uuid,dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.shadow_projection_receipts)','aefce96649ff9129bce745ac550eb468cd9ffc39ae5384b0b1157c33ebff91d7'),
        ('dayu_shadow_execution._build_buy_fill_child_manifest_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,dayu_platform.shadow_position_lots,pg_catalog.uuid,dayu_platform.shadow_admission_reservation_memberships,dayu_platform.shadow_reservations,dayu_platform.shadow_reservations,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_cash_accounts,pg_catalog.json,pg_catalog.json,dayu_platform._shadow_ledger_transactions,dayu_platform._shadow_ledger_postings,pg_catalog.json)','a4eef38acfb6eb7ab8c9a929b9ce5670aa02b4ad919683f90ae04b1dc9d3f3ac'),
        ('dayu_shadow_execution._buy_fill_cash_projection_sha256_v1(dayu_platform.shadow_cash_accounts)','1aa881c1090b06b117929338efa2df269dccb360d3e729f5f995f292c27c4a55'),
        ('dayu_shadow_execution._buy_fill_effect_identity_v1(dayu_platform.execution_effect_bundles)','8061dca0b0ee88b4d3b4490ba60cd71fe9488b787a5014cc2212af355e430b39'),
        ('dayu_shadow_execution._buy_fill_effect_scope_v1(pg_catalog.jsonb)','8107ae0c886bd2437cf1d0def58d7845a291696c44ad4c76e7b3f630465e5516'),
        ('dayu_shadow_execution._buy_fill_g04_transaction_plan_v1(dayu_platform.shadow_fills,dayu_platform.shadow_ledger_transactions,dayu_platform._shadow_ledger_postings)','f637798b901f4e9126a84778e54d86becd4458d9eed16a79c3597dd6cd802310'),
        ('dayu_shadow_execution._buy_fill_key_native_v1(dayu_platform.shadow_orders)','fe4b4eeca1c52c908e1c277cae8bc5e55bc5d6f29d7b82c4e51cdbf6a985a97d'),
        ('dayu_shadow_execution._buy_fill_key_native_v1(dayu_shadow_execution.shadow_execution_requests)','317d2e82d22efc89fad4f10d2df63fca84ebdea80898d3fefcc1b1e71d5c87cb'),
        ('dayu_shadow_execution._buy_fill_state_record_v1(pg_catalog.json,pg_catalog.jsonb,pg_catalog.jsonb,pg_catalog.text,pg_catalog.int8,pg_catalog.bool,pg_catalog.bool)','344a513f855a1e9b0756d2c7dd86e2eb8635768422edebff726ac91fd75375aa'),
        ('dayu_shadow_execution._buy_fill_state_root_v1(pg_catalog.text,pg_catalog.jsonb,pg_catalog.json)','aa35dbf6763fe99405835fd49c9729814e105760cbfb701cdb03e42fd3815fd7'),
        ('dayu_shadow_execution._buy_fill_t1_immutable_v1(dayu_platform.shadow_settlement_obligations)','fda9f5101a5e7014a1b63952a90e11772dc48f18a0948655b64f183210d3eb79'),
        ('dayu_shadow_execution._buy_fill_t1_job_time_v1(pg_catalog.timestamptz)','76e2b77a62a316ba0b173634e2f40e1566ee3eb5dbc57df2264e0585b2d299d1'),
        ('dayu_shadow_execution._buy_fill_transition_checkpoint_child_v1(dayu_platform.execution_effect_bundles,dayu_platform.unit_arm_continuation_checkpoints)','7294ed2c0a755329cd192c9945e8147c7df811b14480bc08bf4620021e275cf2'),
        ('dayu_shadow_execution._buy_fill_transition_last_fx_v1(dayu_platform.execution_effect_bundles)','1fc451585f389d26be3bf7cb926b200ee85ebd1ea5e1616373d1d19ee811fe76'),
        ('dayu_shadow_execution._buy_fill_transition_order_child_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform._shadow_order_events,dayu_platform.shadow_fills)','a400724de0ffdf16485c44d3f5d13ef529c8a1fe7638ced6ed703d08ad350cef'),
        ('dayu_shadow_execution._combined_buy_replay_catalog_v1()','8c718f4a9d2332dc0151f7248f3a4f6c42fbc1904cd48d45b775422ace914cb6'),
        ('dayu_shadow_execution._create_o15_buy_t1_obligation_v1(dayu_platform.shadow_settlement_obligations,dayu_platform._shadow_ledger_postings)','924b9c6bee93daa898ce65088e706c8b56558943ccaaf503b1575951c811af69'),
        ('dayu_shadow_execution._execute_locked_buy_admission_fill_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)','0f3d760578f67292fed3f63b7e1cc8eaeee024a8822ad7dcd223eb9f3cd84429'),
        ('dayu_shadow_execution._execute_locked_buy_fill_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)','f9cf28d0262f53163c0d7345c1b756d001b866ce0843bc3a752fa33f3efc7ff7'),
        ('dayu_shadow_execution._guard_o14_buy_t1_complete_v1()','16d1849b65041deab03ec5dec1e7883b3a2e032e9ac3034f1d96c70b064f52c5'),
        ('dayu_shadow_execution._lock_o15_buy_t1_knowledge_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)','278f398a7b7c062685f2958177b66fca9d361992fa3ac50478116a121e8d08eb'),
        ('dayu_shadow_execution._plan_buy_fill_ledger_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.shadow_reservations)','8f4d445717d0156bad20889eaa06c51a81f44f26934f2aa9cb26166a3fbfe642'),
        ('dayu_shadow_execution._plan_buy_fill_native_leaves_v1(dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots,pg_catalog.bpchar,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.date,pg_catalog.timestamptz)','2993755ad5abf05659730327c804b3091fb962bdfe4b937aefbc958466002c81'),
        ('dayu_shadow_execution._plan_buy_fill_state_roots_v1(dayu_platform.execution_effect_bundles,dayu_platform._shadow_cash_accounts,dayu_platform._shadow_position_lots,dayu_platform.shadow_reservations,dayu_platform.shadow_position_lots,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.int4)','e88222b26cbbca4534196da735fa07b93c8225142df5eb7bfa12a9e17aad7e1c'),
        ('dayu_shadow_execution._plan_buy_fill_t1_detached_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots)','ae6678fed39ab54f8473aa7f0188943d7e3f67ddb25307d10f769059909a9f2c'),
        ('dayu_shadow_execution._plan_buy_fill_t1_ids_v1(pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.uuid)','b4de8f50abba31f733fb9d3d72e47dd64741c6a2f91978289776de0cff59bb4f'),
        ('dayu_shadow_execution._plan_buy_fill_t1_v1(pg_catalog.uuid,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.shadow_projection_receipts,dayu_platform.execution_effect_bundles)','831aab1bf411d0d56526155e3588040c893904b6f68fd7ae4f1a50fc461a210d'),
        ('dayu_shadow_execution._plan_buy_fill_transition_children_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform._shadow_order_events,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_fills)','bf0a68557ccecbb81377d1181b06cd4184bfe598e72bb0292b6d0e5d28ca9b0a'),
        ('dayu_shadow_execution._plan_locked_buy_fill_pre_e_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)','a639e325c1ac40e554c48609b222dc920e2d7d98e0a9c8337472bb3d5049f26c'),
        ('dayu_shadow_execution._plan_locked_initial_buy_fill_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)','95d8adbd1fa32a8769819806738f5195965ff69bd1fa40bc59939e95d74728a2'),
        ('dayu_shadow_execution._read_initial_buy_fill_unit_limit_v1(pg_catalog.uuid,pg_catalog.bpchar,dayu_platform.quant_policy_snapshots,pg_catalog.uuid,pg_catalog.numeric,pg_catalog.json)','ff40c1636a1249d1ef5c83c492aa071e2ccd2b9ced2f39665e31d6d3bcf26d03'),
        ('dayu_shadow_execution._reviewed_buy_producer_manifest_v1()','c6d60618e5c0e7b621ac8009927861b0dfe6f14153a30fde9e75aa1b9f3f9731'),
        ('dayu_shadow_execution._stage_o14_buy_t1_parent_v1(pg_catalog.uuid,dayu_platform.shadow_ledger_transactions,dayu_platform._shadow_ledger_postings)','cf4f178fc0cfbba5f283f99220bbd1eefcf6a7ca4d9711319846b8da05f53577'),
        ('dayu_shadow_execution._verify_buy_fill_ledger_v1(dayu_platform.execution_effect_bundles)','589e1dfe35e03e78df7eac17614d6e8a24900cb017abc0f8342831e11027e664'),
        ('dayu_shadow_execution._verify_buy_producer_deployment_v1()','c4f4c83936a09b14c039f3295ac31027fd294eb034d8a33832e910512a522c9d'),
        ('dayu_shadow_execution._write_buy_fill_order_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform._shadow_order_events,dayu_platform.shadow_fills)','28c5c316d6848b8a598f0afc3c76737e20d4e2788950cf90df6c80c77a82962c')
$manifest$;

CREATE FUNCTION dayu_shadow_execution._verify_buy_combined_deployment_v1()
RETURNS text LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    admission text;
    routines text;
    replay_catalog text;
    mismatch boolean;
    combined text;
    invalid constant text:='SHADOW_BUY_PRODUCER_DEPLOYMENT_INVALID';
BEGIN
    admission:=dayu_shadow_execution._verify_buy_producer_deployment_v1();
    SELECT pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(pg_catalog.string_agg(
               m.signature||' '||m.descriptor_sha256,E'\n' ORDER BY m.signature COLLATE pg_catalog."C"),'UTF8')),'hex'),
           pg_catalog.bool_or(p.oid IS NULL OR p.prokind<>'f' OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
               pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')||E'\n'||
               pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(pg_catalog.pg_get_functiondef(p.oid),'UTF8')),'hex')||
               E'\n'||r.rolname::text||E'\n'||COALESCE(p.proacl::text,'<implicit>'),'UTF8')),'hex')
               IS DISTINCT FROM m.descriptor_sha256)
    INTO routines,mismatch
    FROM dayu_shadow_execution._reviewed_buy_combined_manifest_v1() m
    LEFT JOIN pg_catalog.pg_proc p ON p.oid=pg_catalog.to_regprocedure(m.signature)
    LEFT JOIN pg_catalog.pg_roles r ON r.oid=p.proowner;
    replay_catalog:=dayu_shadow_execution._combined_buy_replay_catalog_v1();
    IF mismatch IS DISTINCT FROM false
       OR routines IS DISTINCT FROM '60526de9f3f334d8cbd6af2a15c80d80ff18c63c8737690dc0e8ff1c82c3a04a'
       OR replay_catalog IS DISTINCT FROM '5ea0976d81d3026c513663a52c9c8f242cf5a88d1c07e2d1b3402cdcda63d546'
       OR NOT EXISTS (
           SELECT 1 FROM pg_catalog.pg_trigger t
           WHERE t.tgrelid='dayu_platform.shadow_ledger_transactions'::pg_catalog.regclass
             AND t.tgname='ct_staged_o14_buy_t1_complete_v1' AND t.tgenabled='O'
             AND NOT t.tgisinternal AND t.tgdeferrable AND t.tginitdeferred
             AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
                  pg_catalog.pg_get_triggerdef(t.oid),'UTF8')),'hex')='9eac3f932a80b65d5427aaba1681d3d1e58fe33b392d0393f093ed66cd7a2b89'
       ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    combined:=pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to('DAYU_BUY_COMBINED_DEPLOYMENT_V1','UTF8')
        ||pg_catalog.decode('00','hex')
        ||pg_catalog.convert_to(admission||E'\n'||routines||E'\n'||replay_catalog,'UTF8')),'hex');
    IF combined IS DISTINCT FROM '7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    RETURN combined;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._dispatch_deployed_buy_producer_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    config dayu_fill_control.producer_config_v1;
    invalid constant text:='SHADOW_BUY_PRODUCER_DEPLOYMENT_INVALID';
BEGIN
    config:=dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);
    IF config.producer_rule_version=1 AND config.producer_body_sha256::text='11929544f27bf6f21cabe06c7926109f28b272c507ca3a091d130a4388474290' THEN
        PERFORM dayu_shadow_execution._assert_deployed_buy_producer_v1(p_tenant,p_request);
        RETURN dayu_shadow_execution._produce_proposal_effects_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    END IF;
    IF config.producer_rule_version IS DISTINCT FROM 1
       OR config.producer_body_sha256::text IS DISTINCT FROM '7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517'
       OR config.producer_body_sha256::text IS DISTINCT FROM
           dayu_shadow_execution._verify_buy_combined_deployment_v1() THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    RETURN dayu_shadow_execution._execute_locked_buy_admission_fill_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._reviewed_buy_combined_manifest_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._verify_buy_combined_deployment_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._dispatch_deployed_buy_producer_v1(uuid,uuid,uuid,uuid,bigint)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._reviewed_buy_combined_manifest_v1(),
    dayu_shadow_execution._verify_buy_combined_deployment_v1(),
    dayu_shadow_execution._dispatch_deployed_buy_producer_v1(uuid,uuid,uuid,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

DO $install$
DECLARE
    original pg_catalog.pg_proc%ROWTYPE;
    installed pg_catalog.pg_proc%ROWTYPE;
    owner_oid oid:='dayu_platform_function_owner'::pg_catalog.regrole;
    app_oid oid:='dayu_platform_app'::pg_catalog.regrole;
    old_call constant text:=
        E' PERFORM dayu_shadow_execution._assert_deployed_buy_producer_v1(p_tenant,p_request);\n'
        ||E' c:=dayu_shadow_execution._produce_proposal_effects_v1(p_tenant,p_request,p_job,p_attempt,p_fence);\n';
    new_call constant text:=
        $route$ IF EXISTS (
  SELECT 1 FROM (VALUES
   ('dayu_shadow_execution._dispatch_deployed_buy_producer_v1(uuid,uuid,uuid,uuid,bigint)',
    'db1ea69b393986dd504c10617bf8a7546261d3c1afb5595b00f703334cc549ee'),
   ('dayu_shadow_execution._verify_buy_combined_deployment_v1()',
    '6a9463062c1c38f0e3fe6f841ca0178597c3cf66cfd7eb999bacb2fc9666268b')
  ) AS expected(signature,descriptor)
  LEFT JOIN pg_catalog.pg_proc p ON p.oid=pg_catalog.to_regprocedure(expected.signature)
  LEFT JOIN pg_catalog.pg_roles r ON r.oid=p.proowner
  WHERE p.oid IS NULL OR p.prokind<>'f' OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
   pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')||E'\n'||
   pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(pg_catalog.pg_get_functiondef(p.oid),'UTF8')),'hex')||
   E'\n'||r.rolname::text||E'\n'||COALESCE(p.proacl::text,'<implicit>'),'UTF8')),'hex')
   IS DISTINCT FROM expected.descriptor
 ) THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_BUY_PRODUCER_DEPLOYMENT_INVALID';
 END IF;
 c:=dayu_shadow_execution._dispatch_deployed_buy_producer_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
$route$;
    invalid constant text:='SHADOW_BUY_COMBINED_DEPLOYMENT_INSTALL_CONFLICT';
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR pg_catalog.current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._verify_buy_combined_deployment_v1();
    SELECT p.* INTO STRICT original FROM pg_catalog.pg_proc p
    WHERE p.oid='dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)'::pg_catalog.regprocedure;
    IF original.proowner<>owner_oid OR original.prokind<>'f' OR original.proretset OR NOT original.prosecdef
       OR original.prorettype<>'dayu_shadow_execution.shadow_commit_result_v1'::pg_catalog.regtype
       OR original.provolatile<>'v' OR original.proparallel<>'u' OR original.proisstrict OR original.pronargdefaults<>0
       OR original.prolang<>(SELECT oid FROM pg_catalog.pg_language WHERE lanname='plpgsql')
       OR original.proconfig IS DISTINCT FROM ARRAY[
            'search_path=pg_catalog, dayu_shadow_execution, dayu_platform','row_security=on','TimeZone=UTC']
       OR NOT EXISTS (
            SELECT 1 FROM pg_catalog.aclexplode(original.proacl) a
            WHERE a.grantee=app_oid AND a.grantor=owner_oid AND a.privilege_type='EXECUTE' AND NOT a.is_grantable
       ) OR EXISTS (
            SELECT 1 FROM pg_catalog.aclexplode(original.proacl) a
            WHERE a.grantee NOT IN (owner_oid,app_oid) OR a.grantor<>owner_oid OR a.privilege_type<>'EXECUTE'
               OR (a.grantee=app_oid AND a.is_grantable)
       )
       OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(original.prosrc,'UTF8')),'hex')
          <>'21fa1806c957f5fef6c9f67dba9b6e2c77dc0d751b04117a9a3ace5024546da0' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE pg_catalog.replace(pg_catalog.pg_get_functiondef(original.oid),old_call,new_call);
    EXECUTE 'SELECT p.* FROM pg_catalog.pg_proc p WHERE p.oid=$1' INTO STRICT installed USING original.oid;
    IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(installed.prosrc,'UTF8')),'hex')
          <>'b785878e88110904506ef3129233739ca19aa405a9a28e736999e0bb9860d62b'
       OR (pg_catalog.to_jsonb(installed)-'prosrc') IS DISTINCT FROM (pg_catalog.to_jsonb(original)-'prosrc') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;
