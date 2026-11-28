"""I1 v5 独立信任根；仅明确授权的来源后继，禁止运行时自采样改签。"""

SOURCE_UPDATES: dict[str, tuple[int, str]] = {'utils/audit_q60_pending_obligations.py': (42763,
                                            '68465229686e13288fa1c5a24fa9b8d151dbd78fba040f438ba8173f198fe876'),
 'utils/q60_body_contract.py': (5922, 'd647bebdf08ba802e96041ea1e20928e97cec6c6d6bc9ac3d5135bb0e8a0dfa0'),
 'utils/q60_body_trusted.py': (19974, 'b6f0a802f2c5b99ad48aa6c2c40a73fd0c7054eeed20353cc8f6ff0ea890f01f'),
 'utils/q60_order_runtime.py': (7729, 'd283f93de4618bd5083086d14736c56d44534ec94733006b3965a16fee7718ee'),
 'utils/q60_provenance_registry.py': (13774,
                                      'dcdb37d1970bffc8ba2264b7cfe5ab21463d280df3e8dd22201b437582cba4be'),
 'utils/run_q60_dependency_closed.py': (18150,
                                        '6ac35be1f0910e70e5ac8b2a49ea24fdda240ad531a425a41728a27e73761124'),
 'utils/run_q60_ordered_prefix.py': (19293,
                                     'df0629b2beda357467526dcd6629ec508220734c057b1bc46b2dfe4432334439')}
REPORT_SHA256 = 'c2ac68683a8f492cd77d278e924ca91fff2ee3275927ba5aee8100255ee0feb4'
