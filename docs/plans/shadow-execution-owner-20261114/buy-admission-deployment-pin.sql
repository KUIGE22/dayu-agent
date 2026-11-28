-- Isolated first BUY ADMISSION deployment. Constants come from the reviewed afc2737
-- candidate, frozen source bodies and their pinned PostgreSQL 16 catalog definitions.
-- Install and DDL replacement use a quiescent transaction. The config declares the
-- reviewed manifest digest, independently of the tenant's release approval.
CREATE FUNCTION dayu_shadow_execution._reviewed_buy_producer_manifest_v1()
RETURNS TABLE(signature text,descriptor_sha256 text)
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog
AS $manifest$
    VALUES
        ('dayu_fill_control._admission_q016_projection_v1(dayu_platform.shadow_cash_accounts)',
         'c1e11917ae0c0436b5ecf89d6895f5ae1e30e8c76b06967d115bb2fcc3a5b8ca'),
        ('dayu_fill_control._admission_recipe_assert_actual_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform._shadow_cash_accounts,dayu_platform._shadow_cash_accounts,dayu_platform._shadow_position_lots,dayu_platform._shadow_position_lots,pg_catalog._uuid,pg_catalog._uuid,dayu_fill_control.admission_recipe_roots_v1)',
         '8cad93e9a59c0eef61a9beb613c5917481eeea5bdea4eebe75c3df7abb0d9b37'),
        ('dayu_fill_control._admission_recipe_expand_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform._shadow_cash_accounts,dayu_platform._shadow_cash_accounts,dayu_platform._shadow_position_lots,dayu_platform._shadow_position_lots,pg_catalog._uuid,pg_catalog._uuid)',
         '37e5f89b7e27e8d4be22e5a95e0dcc09b86ad024b97f8b42a9a401f721a12510'),
        ('dayu_fill_control._admission_recipe_roots_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform._shadow_cash_accounts,dayu_platform._shadow_cash_accounts,dayu_platform._shadow_position_lots,dayu_platform._shadow_position_lots,pg_catalog._uuid,pg_catalog._uuid)',
         '3710f8d439d30eca58c3c61ab529bd0792ef7093fdef115b36e55519ebcf33cc'),
        ('dayu_fill_control._assert_fill_config_tenant_v1(pg_catalog.uuid)',
         'dfcdf8e756489cfeb21987c12a7eaac2fffffb78127ebbe1fd05057725d9fa8b'),
        ('dayu_fill_control._resolve_fill_request_config_v1(pg_catalog.uuid,pg_catalog.uuid)',
         'a078323f7fa9d939cdc1fd2c041636975d635d3563f26f3f16c23d6cb1d15540'),
        ('dayu_fill_control._verified_fill_config_hash_v1(dayu_fill_control.producer_config_v1)',
         '8d015c36450b9895050ac5ad766c83a9a941194ec6561c2fa4fb5885e2a7d121'),
        ('dayu_platform._append_shadow_projection_receipt_v1_internal(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.text,pg_catalog.bytea,pg_catalog.timestamptz)',
         'c46c1c8e78e7f294d3e419696b571826d41284216f9ad5dcfbb8cf7df5c1baf5'),
        ('dayu_platform._economic_hash_v1_internal(pg_catalog.text,pg_catalog.bytea)',
         '05b868fbe23bfdf4c32ada4a660fd8c0464c11fdc285cc5e4eddc88f7adcf75c'),
        ('dayu_platform._economic_plan_authority_v1_internal(dayu_platform.shadow_portfolios,pg_catalog.bpchar,pg_catalog.text,pg_catalog.bytea,pg_catalog.timestamptz)',
         'd4f1a2ad46f0b1a4fc362cf7ac8bb22361e5d0a8356ea8945cb68692c458fd4d'),
        ('dayu_platform._economic_q066_hash_json_v1_internal(dayu_platform.execution_effect_bundles)',
         '5a2b9c8774b8d59f8facdcbef89820f6dd45250a91c1670c799237210d566250'),
        ('dayu_platform._economic_q074_full_json_v1_internal(dayu_platform.shadow_projection_receipts)',
         'f63f8302cae70d25feed9c1e7684ea66fec0be858dea955c47a58f11f2f63d48'),
        ('dayu_platform._economic_uuid_v1_internal(pg_catalog.bytea)',
         'a5dc536ea179b201808fc380dd50b67dd4583d8117c6fe086813cdfd4843666f'),
        ('dayu_platform._ledger_build_native_hashes_v1_internal(dayu_platform.shadow_ledger_transactions,dayu_platform._shadow_ledger_postings,pg_catalog.text,pg_catalog.text)',
         'c1d077b8b3da08779b60006528396ece4edba906aa6a7c5811bb35048efcf4ce'),
        ('dayu_platform._ledger_effect_operation_v2(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)',
         'b3ed6f809f1ce1ec1b9af5a6ecfc57bbdb6c5a5325639372a316630891ca6c42'),
        ('dayu_platform._ledger_effect_plan_v2(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)',
         '8030f7d9fde7f3387d1e23839947dd993a9f2aafbcc67cbc284c0abda4b41e44'),
        ('dayu_platform._ledger_native_assert_hashes_v1_internal(dayu_platform.shadow_ledger_transactions,pg_catalog.text,pg_catalog.text,dayu_platform._shadow_ledger_postings)',
         '5d458d75e3dbe58dd7ea4e5462e99c13385b26ac0278cef836afa2bc8385301a'),
        ('dayu_platform._ledger_native_effect_operation_v1_internal(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,dayu_platform._shadow_ledger_transactions,dayu_platform._shadow_ledger_postings)',
         '4fd5789854a8b6ccf7f55631f2fbcdc3bfe6a31f1c08079efc961e83f8e6a263'),
        ('dayu_platform._ledger_native_relations_v1_internal(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,dayu_platform._shadow_ledger_transactions,dayu_platform._shadow_ledger_postings)',
         '5ac478397f6de50215b2ce6efee032664ca624a1cd7952a0ddc4ff36ec04aec1'),
        ('dayu_platform._ledger_original_relations_v2(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)',
         'd1b6fa5ecaefd484718d5b9c63daac7b6693dbda6469cda50c75b3d72aa40875'),
        ('dayu_platform._ledger_reservation_effect_basis_v2(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.int4,pg_catalog.int4,pg_catalog.int4)',
         '9387a5490d0fdcfdbd8c7d87dcccea8072c637494caed1afd46c470829376112'),
        ('dayu_platform._ledger_resource_projection_v2(dayu_platform.shadow_ledger_postings,pg_catalog.text,pg_catalog.text)',
         '95fa29924da269127c94126732680161d3352ed272ca1ad84820b3cc4b29554a'),
        ('dayu_platform._normal_settlement_q048_hash_v1_internal(dayu_platform.unit_arm_continuation_checkpoints)',
         '0f3953e7d8f6d23229fc9a7859742d9f1023c105f18d3d328db3408cabf48073'),
        ('dayu_platform._post_ledger_transaction_v1_internal(dayu_platform._shadow_ledger_transactions,dayu_platform._shadow_ledger_postings)',
         '36588746a0b5a35e8c57ff06e165c11114ee73a962cf7ef2f6ea385a6158d856'),
        ('dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json,pg_catalog.int4)',
         '6853dce1fa546f426d8467d59b9a8a2c618e78b56fc28dce3d60bbab3cbe5f33'),
        ('dayu_platform.parse_pg_retained_canonical_document_v1(pg_catalog.bytea)',
         '84cee8bc43e7e0f2905d37ebf6a09028d091ec836cb5fcfe786de39b5b6fe4c9'),
        ('dayu_shadow_execution._admission_pre_e_entry_v5(pg_catalog.text,pg_catalog.text,pg_catalog.text)',
         '1bf3b9953c63b86cba916cce6a0ff8b9f6868f5b217a97afa6a08ce1e653dbde'),
        ('dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.baseline_allocation_lines)',
         '39621e8910c4a48d0324e77b9f27af74702965b9e81c5ff4465a786ca50b1b5b'),
        ('dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.quant_policy_snapshots)',
         '7a4f25a37f06015dc9c77e19c9fd57b974a9bb54a366ee0e31f5ee1281e097e8'),
        ('dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.risk_verdicts)',
         '6d7f883c0e4d68d47eab424ee14a6894173d4bcf8a0266a7d445b6e8be8a91f3'),
        ('dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_cash_accounts)',
         '4f5322f934d665c9ef14ed326ef65ae21566e8b16d97506f8b9319a4e2d1e851'),
        ('dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_portfolios)',
         '6108f10741f0ceb22b4e335f01ad4cde41428d03de686794fea5b4ff7dae68fa'),
        ('dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_position_lots)',
         '1deb3d8963492bfe824f3379dd8d2d5d7d59feb320b33c9980a9f37e8303ed7e'),
        ('dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_projection_receipts)',
         '9be48287135c626b7ae32ed628bb346634adc7aecb3d5febb832bd0a62c927a5'),
        ('dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.shadow_reservations)',
         '99c92440460619470e6ddfe741199a81d7c424521386df056dd8ebd28d4343c1'),
        ('dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.trade_proposal_lines)',
         '3f22e24077aaffe55ed9f842b1328dbe86548a2aefcc9d289032ad5e6df602d2'),
        ('dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.trade_proposals)',
         'e7c77633af8419c646b2fbc89663d15120de9345174cc1107c6464e755a64f01'),
        ('dayu_shadow_execution._admission_pre_e_native_v5(dayu_platform.treatment_lines)',
         '0ed06b5ac86a21ba4e4ed1044cd5e1d02b94ae170db0b8c2d791096a8b75f4df'),
        ('dayu_shadow_execution._admit_execution_claim_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)',
         'c1a8e43bd00ff2c02cb8ec66ccb751e88a31880710eb6f822e466ca5432c42c7'),
        ('dayu_shadow_execution._advance_buy_checkpoint_proposal_ready_v1(dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts)',
         'bea7b282bed0fee3e28be729d3f1fef0883d6a0e7b36c9eca666306cbf5addd8'),
        ('dayu_shadow_execution._assert_actual_buy_admission_effect_v1(dayu_platform.execution_effect_bundles)',
         '45e7b406fa5dd5909e13b738ab525704278777f3bcacf45967d240e3fb95e78e'),
        ('dayu_shadow_execution._assert_application_v1(pg_catalog.uuid)',
         '55d9079f45bef54b666af3de08a0c63dad7fee205c520f8a1f0c0b8c6a48be0c'),
        ('dayu_shadow_execution._assert_buy_admission_child_carrier_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_cash_accounts,pg_catalog.bytea)',
         '264316f9c76e8665bec4a99f2449ffc7ab44958c3c60f5af93ac2da47ee48308'),
        ('dayu_shadow_execution._assert_buy_admission_replay_v1(dayu_shadow_execution.shadow_execution_requests,dayu_shadow_execution.buy_admission_replay_v1)',
         '1b6d2f89ea0260884824dbd96b530f532a0066ae35b5678c54bfdb914f9efce5'),
        ('dayu_shadow_execution._assert_shadow_fill_source_approval_v1(pg_catalog.uuid,pg_catalog.json,pg_catalog.bpchar)',
         '29d3609e90b3457a2995be1961bc16698ba75dc9a6c7e85549f69812611142c3'),
        ('dayu_shadow_execution._authorize_request_actor_v1(pg_catalog.uuid,pg_catalog.uuid)',
         'b02fea190afd2b23d51adc8aa5b832d146de5447f8d608b1cc4722aa180349ec'),
        ('dayu_shadow_execution._build_buy_admission_child_manifest_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_admission_reservation_memberships,pg_catalog.json,pg_catalog.uuid,dayu_platform.shadow_ledger_transactions,dayu_platform._shadow_ledger_postings,pg_catalog.json)',
         '963864c41203a85b37c66c7c248128dded477eacfcd6020639ba09e2f7e301e8'),
        ('dayu_shadow_execution._build_buy_admission_order_event_v1(dayu_platform.shadow_orders,dayu_platform.shadow_orders,dayu_platform.shadow_order_events)',
         '19cff01d89c056e2215f080989ebcde8a912084dd50cca8b99372b4be3bbe3b2'),
        ('dayu_shadow_execution._buy_admission_cash_resource_hash_v1(dayu_platform.shadow_cash_accounts)',
         'b80036bc12ffa4dd2ab0ad44a198720629de1287e02fc836b029cf48a8de9e9e'),
        ('dayu_shadow_execution._buy_admission_execution_result_v1(dayu_shadow_execution.shadow_execution_requests,dayu_platform.execution_effect_bundles,dayu_platform.shadow_ledger_transactions)',
         'f3b5818902145114629dc68ce62fa004704041b7302483923aa68a05a9dc6b58'),
        ('dayu_shadow_execution._buy_admission_member_hash_v1(dayu_platform.shadow_admission_reservation_memberships)',
         '7c20f6969d2f02b3707628da6502c92e1f7c5469105cda11645dccba01a9a12e'),
        ('dayu_shadow_execution._buy_admission_order_preimages_v6(dayu_platform.shadow_orders)',
         '83d6d233d5f05af42cb5d525b95386c3a3391451f70fd04881f73d1f773ab999'),
        ('dayu_shadow_execution._buy_admission_receipt_hash_v1(dayu_platform.shadow_admission_receipts)',
         '771b2a0f58fa7bae275e176313f8bbb96717b02127c7c19d9dccce8b48ed39ab'),
        ('dayu_shadow_execution._buy_admission_reservation_delta_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_reservations,dayu_platform.shadow_admission_reservation_memberships)',
         '408869f5e2346b54394414ebe5419c8a74c54fc04fccb42330ff3c619ce6f097'),
        ('dayu_shadow_execution._capture_buy_admission_checkpoint_before_v1(dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts,pg_catalog.uuid)',
         'd0a8eae9032b59094866ea2384a549eb1cadf1958e0ee9c67e1f018e0db51761'),
        ('dayu_shadow_execution._capture_locked_buy_admission_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)',
         'a2e2cb4a48202ab4e95af93aefe9496bf283542def7662a9690bd861ba785b6b'),
        ('dayu_shadow_execution._check_buy_market_reference_v1(pg_catalog.uuid,pg_catalog.uuid)',
         'd5c09677e3aae9191dca5c6e071515a40a75f704a9ec3ba6290f598cf4689e37'),
        ('dayu_shadow_execution._check_execution_claim_v1_internal(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.bool)',
         '2ea8ae3518b9ca75a6dec1cc13d88552f2eaac76a0fd0daf4bf974e24d8f79f1'),
        ('dayu_shadow_execution._guard_shadow_buy_simulation_intent_v1()',
         '0d7468494abe85747ef638839cb30a1928b61cf7b7440455c849cd332520caf4'),
        ('dayu_shadow_execution._immutable_request_v1()',
         '1ff44b344492d54e1d2e3bd8f8abef7c4ee91db844603660988a93c494cc54a3'),
        ('dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)',
         '2fd166a0951a14aa9eee73aeda9dac76f654dec9b9d771252f7eaee68335bcfa'),
        ('dayu_shadow_execution._plan_buy_admission_ledger_v1(dayu_platform.execution_effect_bundles,dayu_platform.trade_proposal_lines,dayu_platform.shadow_cash_accounts,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.numeric)',
         '43f22d9a4897141040e3c1d23ab002c315fb0b19b15a745df503ff8b57a456b0'),
        ('dayu_shadow_execution._plan_buy_admission_order_id_v1(pg_catalog.bpchar)',
         '2ec14dbbd744a7b225d3eed5d0c4f4cfd29954c8b9b56b64ee36ae8109663fd9'),
        ('dayu_shadow_execution._plan_buy_admission_reservation_rows_v1(dayu_platform.execution_effect_bundles,dayu_platform.risk_verdicts,dayu_platform.shadow_cash_accounts,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.numeric)',
         '13ed712c720eccc24aecdf1e4f80d72b2f15ffcb0457fd4d8a19fcbd8b50efeb'),
        ('dayu_shadow_execution._plan_buy_reserve_source_v1(dayu_platform.trade_proposal_lines,dayu_platform.shadow_cash_accounts,pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.bpchar)',
         '356ed30da973ecc25a21ed17eff86839c8ae296633b8020c02b2049efe2e1fe1'),
        ('dayu_shadow_execution._plan_locked_buy_admission_pre_e_v5(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)',
         'f9668ed7d873229d840c2f8d40a4caf4a17bb5eff26d777285d3cca06b8647d2'),
        ('dayu_shadow_execution._plan_locked_buy_owner_admission_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)',
         '54ab2e12f277689ced7498b32e4b6d89746b55de01ee9229bba1fbf026010c0a'),
        ('dayu_shadow_execution._plan_shadow_buy_simulation_intent_v1(pg_catalog.uuid,pg_catalog.uuid)',
         'f6f9734a962f5f96e9738b47374b29a73cce55274956733295f86ce3fddc73bd'),
        ('dayu_shadow_execution._prepare_buy_admission_effect_carrier_v1(dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts,dayu_platform._shadow_position_lots,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.numeric,pg_catalog.timestamptz)',
         'c6c82de9e84d8c3ad4c82009d224c623c6f00178f39798fb797370e57cbb8e73'),
        ('dayu_shadow_execution._produce_proposal_effects_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)',
         '61483f96ecf53c11e4b8877355e274b3a6cc885c1ec74e9482b4cc89f50018ea'),
        ('dayu_shadow_execution._read_buy_admission_replay_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)',
         '0e06548551104ed06e6f2c8d10c75416957f4553f74d977f813febf27b7781ec'),
        ('dayu_shadow_execution._read_buy_checkpoint_treatment_source_v1(pg_catalog.uuid,pg_catalog.uuid)',
         'c36212a57e59969158432b8ccf927531053cd472fc91fb4fbf10ca1e1f1b4e1d'),
        ('dayu_shadow_execution._read_buy_owner_economic_inputs_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)',
         'c51f20c1abccd431f0c48e8fefbe166773bc76afcd0cf3e5711b84f4b5bf4a60'),
        ('dayu_shadow_execution._read_locked_buy_owner_funding_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)',
         '51672cba26eb0a38d5cbcbddc26539dffd1b877f755dd7bf340e94dbf26b0ca2'),
        ('dayu_shadow_execution._read_sealed_shadow_fill_config_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)',
         '766240ee67e889d6f89ae5cb92372aa8672ce211ae292d20fa2b9580cb828a18'),
        ('dayu_shadow_execution._read_shadow_buy_simulation_intent_v1(pg_catalog.uuid,pg_catalog.uuid)',
         'e71469d20da5bea58786f3afb0d69a5bc0b1389ebc8a09151c7cce3cba684c6d'),
        ('dayu_shadow_execution._read_shadow_fill_calendar_session_v1(pg_catalog.uuid,pg_catalog.bpchar,pg_catalog.json,pg_catalog.json,pg_catalog.int8)',
         '93332b824fb8ba864cdaa9eb3f89eb7f7de5f73c641d106298a030fedde46638'),
        ('dayu_shadow_execution._read_shadow_fill_inline_artifact_v1(pg_catalog.uuid,pg_catalog.json)',
         '8295db0dd5448876fd5dbcf58d7a71b9fd7def800497e2d2988b5cdb92c7750b'),
        ('dayu_shadow_execution._read_shadow_fill_source_slice_v1(pg_catalog.uuid,pg_catalog.json)',
         '67e5f354d0134afa36fe06791b591eb88ec39c197a38d7636f3b4ef496d85f60'),
        ('dayu_shadow_execution._read_single_buy_population_v1(pg_catalog.uuid,pg_catalog.uuid)',
         '1c16adebb616673d05a123b407a8f2541e4321909f499034974c1b397c30db3e'),
        ('dayu_shadow_execution._recheck_locked_execution_claim_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)',
         'ddf52e00c7ca89b115f98ece4f926711ce28374b4852be841e80a5eef3eacb94'),
        ('dayu_shadow_execution._request_hash_v1(dayu_shadow_execution.shadow_execution_requests)',
         'fb1c2ed4c88932a895dc07cbb97b8eb381e09424c9f99e85fd44197d204adc37'),
        ('dayu_shadow_execution._request_payload_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)',
         '531ffb9ae3144f123349df2843168f98ec2e3b5e70b9861fb8ac61f6059f1628'),
        ('dayu_shadow_execution._resolve_shadow_fill_market_source_v1(pg_catalog.uuid,pg_catalog.uuid)',
         'd9dc460826e270ce4e9829ef87ab895b7a9019f4fa33c50d52c60327fca8f678'),
        ('dayu_shadow_execution._retain_buy_admission_replay_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bytea,dayu_platform.shadow_projection_receipts,pg_catalog.timestamptz,dayu_shadow_execution.shadow_commit_result_v1)',
         'cc28f579e718f04e955dc8b4387848d3f30fbf06073e11c352300da3543b6142'),
        ('dayu_shadow_execution._seal_buy_admission_effect_carrier_v1(dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_portfolios,dayu_platform._shadow_cash_accounts,dayu_platform._shadow_cash_accounts,dayu_platform._shadow_position_lots,pg_catalog.bytea,pg_catalog.bytea,dayu_platform.shadow_projection_receipts)',
         '5d5325d3ea48ab0e38aadb25b13979a2089020de5c695c6783e559ae923d2e1b'),
        ('dayu_shadow_execution._seal_buy_admission_member_row_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_admission_receipts,dayu_platform.shadow_reservations,dayu_platform.shadow_projection_receipts)',
         'b1bb2d76870e4deb6bf5268901866e31f1f3f2e24e75f6d1373bd2efcf9d6844'),
        ('dayu_shadow_execution._seal_buy_admission_reservation_rows_v1(dayu_platform.execution_effect_bundles,dayu_platform.risk_verdicts,dayu_platform.shadow_cash_accounts,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.numeric)',
         'b4aba61a6bc25a5551bed29aff79f6b3aa95a7a8169d5400be1b3b4513cee267'),
        ('dayu_shadow_execution._seal_buy_admission_reservation_v1(dayu_platform.shadow_reservations)',
         '1fc86941a1bafe42a5c0c2f29347bfb2876b78a3bf315f4b1ea7d5812d7b5cdb'),
        ('dayu_shadow_execution._seal_shadow_buy_simulation_intent_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8)',
         'c458a50f5f5d6bd329f240609af4f181fc91f3a8a65fc0ee9393271850f68e89'),
        ('dayu_shadow_execution._select_shadow_fill_sources_snapshot_v1(pg_catalog.uuid,pg_catalog.uuid)',
         'afb21cd2815c2ebf1ddfb83cfe23dfbd2070de171588280f1f16b3e50c435849'),
        ('dayu_shadow_execution._select_shadow_fill_tradability_v1(pg_catalog.uuid,pg_catalog.json,pg_catalog.json,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.timestamptz,pg_catalog.timestamptz,pg_catalog.timestamptz,pg_catalog.bpchar)',
         '9f74cc9acd03cd65722a4b89c6514cbc754b55666fd1cbac90520188f0f3e671'),
        ('dayu_shadow_execution._shadow_buy_simulation_intent_id_v1(pg_catalog.uuid,pg_catalog.uuid)',
         '9093835832c7f06c665d58c30d38f593db0338527b8916df2db32f330b305b6a'),
        ('dayu_shadow_execution._shadow_fill_config_receipt_v1(dayu_fill_source.release_approvals_v1,pg_catalog.bpchar)',
         '1b1b0ea0ef6857fc9599cdc4aea6ef792ca5abe0ce83da9dbe6cd85162891abc'),
        ('dayu_shadow_execution._source_refs_sha256_v1(pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar)',
         '9dcafecfe5cea65147d98af2a13271e885df9440b1164bb219d27f2a0aa68764'),
        ('dayu_shadow_execution._validate_commit_v1(dayu_shadow_execution.shadow_execution_requests,dayu_shadow_execution.shadow_commit_result_v1)',
         '75004e72610b8a582b9ab29e3c41b929c5fddddf573b681b9b12d64946eeeae7'),
        ('dayu_shadow_execution._verify_committed_buy_admission_ledger_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.uuid,pg_catalog.int8)',
         '2135895ac15d70b10a8d590c404a626d03d3bccebe5206ca48dd722688cbb0cf'),
        ('dayu_shadow_execution._verify_shadow_fill_config_origin_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.bpchar)',
         '4fcdb5ee45e69a9b15ab6992d4ba986f2f611140a7054419d9e54fed84143255'),
        ('dayu_shadow_execution._write_buy_admission_order_v1(pg_catalog.bpchar,dayu_platform.execution_effect_bundles,dayu_platform.shadow_admission_receipts,dayu_platform.shadow_admission_reservation_memberships)',
         '7e2bbdb341daa66fc191027be7f9dec77473a9476c4e20f024499d2babadfd17'),
        ('dayu_shadow_execution._write_shadow_buy_simulation_intent_v1(dayu_platform.quant_artifacts)',
         '5f3e1282889dec67cf9c86b03e2c61fe54f962fee1698688831452f2ff4ba1d6')
$manifest$;

CREATE FUNCTION dayu_shadow_execution._verify_buy_producer_deployment_v1() RETURNS text
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    deployment_sha256 text;
    mismatch boolean;
    owner_oid oid:='dayu_platform_function_owner'::pg_catalog.regrole;
    writer_oid oid:='dayu_shadow_buy_intent_writer'::pg_catalog.regrole;
    invalid constant text:='SHADOW_BUY_PRODUCER_DEPLOYMENT_INVALID';
BEGIN
    IF pg_catalog.current_setting('server_encoding')<>'UTF8'
       OR pg_catalog.pg_my_temp_schema()<>0
       OR EXISTS (
            SELECT 1 FROM pg_catalog.pg_roles r
            WHERE r.oid IN (owner_oid,writer_oid)
              AND (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolcreatedb
                   OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
       ) OR EXISTS (
            SELECT 1 FROM pg_catalog.pg_auth_members m
            WHERE m.roleid IN (owner_oid,writer_oid) OR m.member IN (owner_oid,writer_oid)
       ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT pg_catalog.encode(pg_catalog.sha256(
                pg_catalog.convert_to('DAYU_BUY_ADMISSION_DEPLOYMENT_V1','UTF8')||pg_catalog.decode('00','hex')||
                pg_catalog.convert_to(pg_catalog.string_agg(m.signature||' '||m.descriptor_sha256,
                                                           E'\n' ORDER BY m.signature COLLATE pg_catalog."C"),'UTF8')),'hex'),
           pg_catalog.bool_or(
                p.oid IS NULL OR p.prokind<>'f'
                OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
                    pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')||E'\n'||
                    pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(pg_catalog.pg_get_functiondef(p.oid),'UTF8')),'hex')||
                    E'\n'||r.rolname::text||E'\n'||p.proacl::text,'UTF8')),'hex') IS DISTINCT FROM m.descriptor_sha256)
    INTO deployment_sha256,mismatch
    FROM dayu_shadow_execution._reviewed_buy_producer_manifest_v1() m
    LEFT JOIN pg_catalog.pg_proc p ON p.oid=pg_catalog.to_regprocedure(m.signature)
    LEFT JOIN pg_catalog.pg_roles r ON r.oid=p.proowner;
    IF mismatch IS DISTINCT FROM false
       OR deployment_sha256 IS DISTINCT FROM '11929544f27bf6f21cabe06c7926109f28b272c507ca3a091d130a4388474290' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    RETURN deployment_sha256;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._assert_deployed_buy_producer_v1(p_tenant uuid,p_request uuid)
RETURNS void LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    config dayu_fill_control.producer_config_v1;
    deployment_sha256 text;
BEGIN
    deployment_sha256:=dayu_shadow_execution._verify_buy_producer_deployment_v1();
    config:=dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);
    IF config.producer_rule_version IS DISTINCT FROM 1
       OR config.producer_body_sha256::text IS DISTINCT FROM deployment_sha256 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_BUY_PRODUCER_DEPLOYMENT_INVALID';
    END IF;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._reviewed_buy_producer_manifest_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._verify_buy_producer_deployment_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._assert_deployed_buy_producer_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._reviewed_buy_producer_manifest_v1(),
    dayu_shadow_execution._verify_buy_producer_deployment_v1(),
    dayu_shadow_execution._assert_deployed_buy_producer_v1(uuid,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

-- Only augment the exact preceding v6 config-binding candidate. Preserve OID, ABI and ACL.
DO $install$
DECLARE
    original pg_catalog.pg_proc%ROWTYPE;
    installed pg_catalog.pg_proc%ROWTYPE;
    owner_oid oid:='dayu_platform_function_owner'::pg_catalog.regrole;
    app_oid oid:='dayu_platform_app'::pg_catalog.regrole;
    old_call constant text:=E' PERFORM dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);\n';
    new_call constant text:=E' PERFORM dayu_shadow_execution._assert_deployed_buy_producer_v1(p_tenant,p_request);\n';
    invalid constant text:='SHADOW_BUY_PRODUCER_DEPLOYMENT_INSTALL_CONFLICT';
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR pg_catalog.current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._verify_buy_producer_deployment_v1();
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
          <>'7d5ec4c2abe7164d39ca15f159995f6903ee4a3110ee67bc796cd5afb675b921' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE pg_catalog.replace(pg_catalog.pg_get_functiondef(original.oid),old_call,new_call);
    SELECT p.* INTO STRICT installed FROM pg_catalog.pg_proc p WHERE p.oid=original.oid;
    IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(installed.prosrc,'UTF8')),'hex')
          <>'21fa1806c957f5fef6c9f67dba9b6e2c77dc0d751b04117a9a3ace5024546da0'
       OR (pg_catalog.to_jsonb(installed)-'prosrc') IS DISTINCT FROM (pg_catalog.to_jsonb(original)-'prosrc') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;
