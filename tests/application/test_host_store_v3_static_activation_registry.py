"""复核 Host V3 原十叶字节身份及安全只读的安装测量。"""

import os
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from dayu.packaging.host_store_v3 import static_activation_registry as registry

pytestmark = pytest.mark.unit
_DEPLOYMENT_ERROR = "^HOST_STORE_STATIC_DEPLOYMENT_REGISTRY_INVALID$"
_ACTIVATION_ERROR = "^HOST_STORE_ACTIVATION_TRUTH_INVALID$"

# 来自隔离的独立标准库编码器，来源 SHA-256 为
# 899ebc3437f2a411e5a4dc212b6901e5638f84046dbea29bd33404e231b9eb2e。
_SCHEMA_SHA = bytes.fromhex("57ebc490764c4b494b64e52df77bfb22cd795a804f2df65c8c60dc104cfa94a1")
_HANDLER_SHA = bytes.fromhex("6ced5cbbc13204293ac79dea58637763a1fd72ab89559d0250f47d3fd95bfa98")
_DEPLOYMENT_SHA = bytes.fromhex("c617764746af3909b9fffcd228f2bc95e9f17f7c72d04e758e896044a0233185")
_DEPLOYMENT_CBOR = bytes.fromhex(
    "a30001010a028aa60001016d5354415449435f534348454d4102781e646179752f686f73742f686f73745f73746f72655f73"
    "6368656d612e707903010458203e44dd8d5af1fe076e69f812d43215d0ea04b40609b0892eabf43615e7e1d1bc0558202537"
    "902733f18a145961008034d77e070b063d065f8131ac8068c1da97d3544ea6000201735354415449435f534348454d415f46"
    "454e4345027824646179752f686f73742f686f73745f73746f72655f736368656d615f66656e63652e70790301045820d295"
    "584b49134fd295d32b2503921b3dcc98ac28f4bc3163e176d57eaca46d180558204b14a1befc0873d89cd5000f9aee8793df"
    "0e6dce08991070112680e00e37bef7a6000301781a5354415449435f4f5045524154494f4e5f434f4e54524143545302782e"
    "646179752f686f73742f686f73745f73746f72655f76335f6f7065726174696f6e5f636f6e7472616374732e707903010458"
    "205b3aeb89c7c0c6e9f2530825168e4bfcd391da30eeea99cbdbab334aa64a948f055820c7c07c620f4fcd178cdd1961af6b"
    "296fa9d18dba564de44723a514b81251cc06a6000401781a5354415449435f41435449564154494f4e5f5245474953545259"
    "02783a646179752f7061636b6167696e672f686f73745f73746f72655f76332f7374617469635f61637469766174696f6e5f"
    "72656769737472792e70790301045820a2912a5f5514327f528e5516bfb45c5ac670934e6453fb2408b65460ad2ed9640558"
    "207280beb0814597d9c52bdfec7e301442b8177af3e185a7a4a28f26a3ad6ecca6a6000501755354415449435f48414e444c"
    "45525f424f44494553027837646179752f7061636b6167696e672f686f73745f73746f72655f76332f72756e74696d655f62"
    "726f6b65725f68616e646c6572732e70790301045820c838b36e93e03ae605f083a1fa5e7b0298eb08b2ad768a4d74bd0294"
    "11a625a4055820cc4ae6cf0c0ec36a299597f45c8a0c6c58f474a6bb815d85813e1a82766255d6a6000601764355544f5645"
    "525f52554e54494d455f42524f4b455202782e646179752f7061636b6167696e672f686f73745f73746f72655f76332f7275"
    "6e74696d655f62726f6b65722e707903010458202a2ce5c730f01b3eef5434088c834cdc7302b417d6bc2cc39e40a35b6afc"
    "611d05582057ed8375e8b4b6178a6efd07d664de2520676f5f66f7cb27053ffb4021ef6958a6000701744355544f5645525f"
    "41444d494e5f434c49454e5402783d646179752f636c692f776f726b73706163655f6d6967726174696f6e732f686f73745f"
    "73746f72655f76335f6375746f7665725f636c69656e742e707903010458204be104cb3011724554a43a6b2f1143214320dd"
    "89497ca6056ae44e57a8b96648055820e6624e94c3e4cf5d9da133fe7ac19387a3a7583b1a940de5865adb17a5a8a813a600"
    "080176555345525f534552564943455f494e5354414c4c4552027832646179752f7061636b6167696e672f686f73745f7374"
    "6f72655f76332f696e7374616c6c5f73757065727669736f722e70790301045820d338d5bcc9c6d0a8a7ecc873a7b5591833"
    "e6cdcd2c2d5931e9d2ff3918c30d610558202c88118d1ffc72ddcba619dc808127dda817b700236c66e0becb72dce8edb952"
    "a6000901724d41434f535f52554e54494d455f554e4954027855646179752f7061636b6167696e672f686f73745f73746f72"
    "655f76332f6173736574732f6d61636f732f636f6d2e646179752e686f73742d73746f72652d76332d72756e74696d652d62"
    "726f6b65722e706c697374030104582087a66ece5e958ed66660e19ed48edcd6d64af4521708081696e303897eab60320558"
    "201157020d52fbad7ee4d53367b8de87cebb9abfdf74ac52628adcf0bc46a8ac92a6000a01724c494e55585f52554e54494d"
    "455f554e4954027853646179752f7061636b6167696e672f686f73745f73746f72655f76332f6173736574732f6c696e7578"
    "2f646179752d686f73742d73746f72652d76332d72756e74696d652d62726f6b65722e73657276696365030104582020a7c0"
    "0aad67a138ff3349a500737ad90639b013dea3ec534115d389a3d8ae8b0558201c1e4f40b243d90810cf193033e60c86e48e"
    "a29137fc7bcd463fe3fe393a14d8"
)
_GOLDEN_LEAVES = (
    (
        1,
        'STATIC_SCHEMA',
        'dayu/host/host_store_schema.py',
        '3e44dd8d5af1fe076e69f812d43215d0ea04b40609b0892eabf43615e7e1d1bc',
        '2537902733f18a145961008034d77e070b063d065f8131ac8068c1da97d3544e',
    ),
    (
        2,
        'STATIC_SCHEMA_FENCE',
        'dayu/host/host_store_schema_fence.py',
        'd295584b49134fd295d32b2503921b3dcc98ac28f4bc3163e176d57eaca46d18',
        '4b14a1befc0873d89cd5000f9aee8793df0e6dce08991070112680e00e37bef7',
    ),
    (
        3,
        'STATIC_OPERATION_CONTRACTS',
        'dayu/host/host_store_v3_operation_contracts.py',
        '5b3aeb89c7c0c6e9f2530825168e4bfcd391da30eeea99cbdbab334aa64a948f',
        'c7c07c620f4fcd178cdd1961af6b296fa9d18dba564de44723a514b81251cc06',
    ),
    (
        4,
        'STATIC_ACTIVATION_REGISTRY',
        'dayu/packaging/host_store_v3/static_activation_registry.py',
        'a2912a5f5514327f528e5516bfb45c5ac670934e6453fb2408b65460ad2ed964',
        '7280beb0814597d9c52bdfec7e301442b8177af3e185a7a4a28f26a3ad6ecca6',
    ),
    (
        5,
        'STATIC_HANDLER_BODIES',
        'dayu/packaging/host_store_v3/runtime_broker_handlers.py',
        'c838b36e93e03ae605f083a1fa5e7b0298eb08b2ad768a4d74bd029411a625a4',
        'cc4ae6cf0c0ec36a299597f45c8a0c6c58f474a6bb815d85813e1a82766255d6',
    ),
    (
        6,
        'CUTOVER_RUNTIME_BROKER',
        'dayu/packaging/host_store_v3/runtime_broker.py',
        '2a2ce5c730f01b3eef5434088c834cdc7302b417d6bc2cc39e40a35b6afc611d',
        '57ed8375e8b4b6178a6efd07d664de2520676f5f66f7cb27053ffb4021ef6958',
    ),
    (
        7,
        'CUTOVER_ADMIN_CLIENT',
        'dayu/cli/workspace_migrations/host_store_v3_cutover_client.py',
        '4be104cb3011724554a43a6b2f1143214320dd89497ca6056ae44e57a8b96648',
        'e6624e94c3e4cf5d9da133fe7ac19387a3a7583b1a940de5865adb17a5a8a813',
    ),
    (
        8,
        'USER_SERVICE_INSTALLER',
        'dayu/packaging/host_store_v3/install_supervisor.py',
        'd338d5bcc9c6d0a8a7ecc873a7b5591833e6cdcd2c2d5931e9d2ff3918c30d61',
        '2c88118d1ffc72ddcba619dc808127dda817b700236c66e0becb72dce8edb952',
    ),
    (
        9,
        'MACOS_RUNTIME_UNIT',
        'dayu/packaging/host_store_v3/assets/macos/com.dayu.host-store-v3-runtime-broker.plist',
        '87a66ece5e958ed66660e19ed48edcd6d64af4521708081696e303897eab6032',
        '1157020d52fbad7ee4d53367b8de87cebb9abfdf74ac52628adcf0bc46a8ac92',
    ),
    (
        10,
        'LINUX_RUNTIME_UNIT',
        'dayu/packaging/host_store_v3/assets/linux/dayu-host-store-v3-runtime-broker.service',
        '20a7c00aad67a138ff3349a500737ad90639b013dea3ec534115d389a3d8ae8b',
        '1c1e4f40b243d90810cf193033e60c86e48ea29137fc7bcd463fe3fe393a14d8',
    ),
)
_ACTIVATION_VECTORS = (
    (
        0,
        "a5000101582057ebc490764c4b494b64e52df77bfb22cd795a804f2df65c8c60dc104cfa94a10258206ced5cbbc13204293a"
        "c79dea58637763a1fd72ab89559d0250f47d3fd95bfa98035820c617764746af3909b9fffcd228f2bc95e9f17f7c72d04e75"
        "8e896044a02331850400",
        "4726dc09738f9fc8968d474d1c8f5cdbf4bd22a50e054f655eabb8b41c3d5a92",
    ),
    (
        1,
        "a5000101582057ebc490764c4b494b64e52df77bfb22cd795a804f2df65c8c60dc104cfa94a10258206ced5cbbc13204293a"
        "c79dea58637763a1fd72ab89559d0250f47d3fd95bfa98035820c617764746af3909b9fffcd228f2bc95e9f17f7c72d04e75"
        "8e896044a02331850401",
        "4c7b5ebbbd6332ad132da12d56eac9c2e336f0834d1a20f35fa93b5705ab07b1",
    ),
    (
        2,
        "a5000101582057ebc490764c4b494b64e52df77bfb22cd795a804f2df65c8c60dc104cfa94a10258206ced5cbbc13204293a"
        "c79dea58637763a1fd72ab89559d0250f47d3fd95bfa98035820c617764746af3909b9fffcd228f2bc95e9f17f7c72d04e75"
        "8e896044a02331850402",
        "b39e4bdb261fe531a3c2ef0f1bd9409ceb2afc05fe8c163cc681ae4b9700da02",
    ),
    (
        3,
        "a5000101582057ebc490764c4b494b64e52df77bfb22cd795a804f2df65c8c60dc104cfa94a10258206ced5cbbc13204293a"
        "c79dea58637763a1fd72ab89559d0250f47d3fd95bfa98035820c617764746af3909b9fffcd228f2bc95e9f17f7c72d04e75"
        "8e896044a02331850403",
        "4db64730b0a754affc74e3989146e690e728973dcd046eacc5bed7f305a97e9c",
    ),
)
_LEAF_MUTATIONS = (
    (1, "043819f319ec8bdb9c5e0b43f3dce06ff24ea57786c9ed3f2b5bfc05ea5ea849", (
        "987dccc40b70411ed771a5260df61075050644d0e9e5171bd368f1e3708749aa",
        "c127b336efbf77cc68a94e92673702063a68c5545fe99c26773851e1cae1707b",
        "76ff10cf942e54a3093d58f5fd22b63ad39f8a029a40a73eb0bab5457f083fa1",
        "a1b9586ba8814187519ad88e7eacebd2f1411d6993bbffa0f935923efee9dcbd",
    )),
    (2, "a12fd7c48fa6c67954db65535354dd84396780798ed6cd1f936383558dd8c7f0", (
        "cbb87f95a10451f22a66ba3c572b3e752d44d923b807b6ccddf799a32989f8a5",
        "432dbe8d30e3f55ffda403c201ce7a1e53862e928efbfb80193ffff7acc45217",
        "2a95d7951e910903a7f92fbc2a06f92a030c31ca4325148bbdb8942af32b26db",
        "a92bb0d34f10cdfdfd4cd652c5f052e2d349c95bd04014b231cf946a946ad4cd",
    )),
    (3, "c281529c306221a3f7bc77fa570f278b9d907eab2bb0e8137908c8c9513b6ed2", (
        "ed75b8bf9056c80d3604c0f615e60388e84a3c6c5c329e52bf66973d614a487e",
        "d63867c9665de50c8bc30377a8c2aa2df2442aefe100626077128c11f4a98826",
        "22ca3250c7e227b16c524c4a59764946864b1ef199be6b0700924133367db45a",
        "870df6e0a67cf507d9988e5a7ad3be3718088972a6c3df90e4a635f9ce2476d5",
    )),
    (4, "4cc82287b07ff188f6864e0180b8b9d375c9c52241478124ba0fb225a9c143e4", (
        "3511b14984195444908cb5770c8bbb97bce63b4f8cb09ef2cc6e84d2676bb878",
        "3ffd55cc72fb7121b7dd4cc48017a93c15b9f53973fe7ce0abb136df2655bc82",
        "107a6046f373ad49cc542bbdbfa479f0514376b4be554c428a8e55e87da8b80e",
        "3f5b438b8e5166d062b998ff393a1b2796b9ad33be82c2f53417107a775f757a",
    )),
    (5, "ed5548716ed868ad9c7f34f705e31c9764766b30a8c6b461f900bc151c44c4c1", (
        "f97c628b5ee1b38e9b6817575896a0536a2dabe4f0900280a820a73403b91f38",
        "8e89b6f827e420077088a664ef86eb6adcdf572228e46e4ede29eeacb7ff371f",
        "ad7f983577581baff51ab6afbca71f13638e9e696005e192a37fd36747f2d829",
        "d47ab3dd96ea4dcc7ec50997b114fe57ed0e0c7ea3606a17e4967e9657da8dc6",
    )),
    (6, "947ae048ac3d170b949923efd292b9d8dce9f63290ccb000f88c14c716ed6a63", (
        "d6e0db858ec60f809c6927854af0d89c5b63b0cb96a6b1b9d3decef958f842d7",
        "1d695f54c2e2aa61f443b19c94dd0e4efd0f523cf979def2697575dfb2052770",
        "cd95fd74f688d9314764402ea471be875c38c79ef93be0ad8897317caefc043b",
        "c212abbe0c4c1b80b03823f5eb95ff2255f3d7efbaafbb619b6708789753e061",
    )),
    (7, "a320b59f55ebc8b327b181e5886b522ff45262123dd7632073f73200b595d4bc", (
        "2b1e12cb349cad0cdd58286205d00888a0dd1d831bb28cb106f99fe13e47ea4d",
        "8cbba998463750562ecd5fa60819bb183177db96304ba985ea3d067164b18928",
        "93a7b33ccde8a5a1d9d70a8da86161c26d7188f89086295eebb542c54e2d2060",
        "6a0050d92eb493fddd2722e2b63e13c47615557ead67f9185ce3457c51ed505e",
    )),
    (8, "d7e651b7500d05baba3398e7e48e0ce7e7b32a6ed1243a39a12db584acd48020", (
        "5c217851f5581a05db2895e1cf1f269d3c2266291cd651340906b5dc5ab7fe33",
        "bef36f3c16dab8c62b121ce04ab402ee342c3d97a8abcb5313b7eaf6099de3a9",
        "c64f7279cd48d62931e6a813797f3f262357754374428b9904fa680084f9241f",
        "cfd080a3a7e6d87244fd45e6a75e3535a4b8722c6299ea5f310816bd789d7cee",
    )),
    (9, "2810a2d30b94c8ba6ac5f3c74808a2a3b4b8ad9d282f910b0fa91acc2e4449bb", (
        "1be81e16e890136e066dee4e7ff604996143e91da89827ddd60abddcd9e9c46d",
        "69df0baf4791243dcc9a19e3949c027ffcda440dc6c9d3eec3d8c0ab62a03552",
        "807b6850b406a439c134d263f57f8f78d2057af599d42375dcd9eb2e4c8dd22b",
        "4c714dadae4ccb9d11431c006d8aa9029768979cfe9d19285cf452da6d1c5864",
    )),
    (10, "b840e2eddd97631898775cf1b64c22927754dab800c54084cb954b31ae8d0760", (
        "e7a6b4bfc085d15d6e660066aceabb7bc9ea0f13fe5fb09f168ea90d5d35cc0e",
        "a72f98ca69fdef532d49a3b34fb903cad7016bcc7058927f7532be9ab11c3a94",
        "3d68e1935ffd26fd224b78c05d28a72d44960e87df8d56270cb39878c9ca425c",
        "8381f27e0fd894b824d81e74c62c6d0677c4c16e872ce71b3552c91808be57d9",
    )),
)


def _seed_bytes(path: str, *, mutated: bool = False) -> bytes:
    """重建独立 oracle 中带非文本字节的合成源叶。

    Args:
        path: fixture 的原相对静态角色。
        mutated: 选择逐叶独立 mutation oracle 的输入。
    Returns:
        合成叶字节，保留尾部换行。
    Raises:
        UnicodeError: 测试 fixture 路径文字非法。
    """
    raw = path.encode() + b"\0\xff\n"
    return raw[:-1] + b"!" if mutated else raw


def _leaves(mutation: int = 0) -> tuple[registry.StaticDeploymentLeafV1, ...]:
    """生成一组按原 oracle 顺序的生产字节测量值。

    Args:
        mutation: 要单独改变的叶序号，0 保持原合成输入。
    Returns:
        十条完整测量结果。
    Raises:
        HostStoreStaticDeploymentRegistryError: 源规范与 fixture 漂移。
    """
    return tuple(
        registry.measure_static_deployment_leaf_v1(ordinal, _seed_bytes(path, mutated=ordinal == mutation))
        for ordinal, _, path, _, _ in _GOLDEN_LEAVES
    )


def _sample_identity(path: Path) -> registry.StaticDeploymentRootV1:
    """给只属于测试的安装根记录独立于测量的目录身份。

    Args:
        path: 已位于 tmp_path 下的真实文件夹。
    Returns:
        精确绑定原绝对根设备、inode、持有者和权限。
    Raises:
        OSError: 路径不可读。
    """
    info = path.stat()
    return registry.StaticDeploymentRootV1(str(path), info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode)


@pytest.fixture
def installation(tmp_path: Path) -> tuple[Path, registry.StaticDeploymentRootV1]:
    """写入十个合成受控文件，随后另取全部物理 inode 证据。

    Args:
        tmp_path: pytest 拥有的隔离根。
    Returns:
        规范安装路径和独立只读根证明。
    Raises:
        OSError: 合成树建立失败。
    """
    root = tmp_path.resolve() / "isolated-install"
    for _, _, name, _, _ in _GOLDEN_LEAVES:
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(_seed_bytes(name))
    return root, _sample_identity(root)


def test_static_deployment_exact_ten_leaf_and_four_bitmap_goldens() -> None:
    """将原十项各自摘要、两种 CBOR 前像和四个位图与独立 oracle 对照。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一领域、叶规格、长度或 canonical bytes 漂移。
    """
    leaves = _leaves()
    for (ordinal, kind, path, preimage, leaf_sha), measured in zip(_GOLDEN_LEAVES, leaves, strict=True):
        assert (measured.ordinal, measured.leaf_kind, measured.canonical_path, measured.artifact_version) == (
            ordinal, kind, path, 1,
        )
        assert measured.preimage_sha256.hex() == preimage and measured.leaf_sha256.hex() == leaf_sha
    deployment = registry.StaticDeploymentRegistryV1(leaves)
    assert deployment.canonical_bytes == _DEPLOYMENT_CBOR
    assert deployment.deployment_sha256 == _DEPLOYMENT_SHA
    for bitmap, cbor, digest in _ACTIVATION_VECTORS:
        activation = registry.StaticActivationRegistryV1(_SCHEMA_SHA, _HANDLER_SHA, deployment.deployment_sha256, bitmap)
        assert activation.canonical_bytes.hex() == cbor and activation.manifest_sha256.hex() == digest


@pytest.mark.parametrize(("ordinal", "deployment_sha", "activation_shas"), _LEAF_MUTATIONS)
def test_each_static_leaf_changes_deployment_and_every_manifest(
    ordinal: int, deployment_sha: str, activation_shas: tuple[str, ...],
) -> None:
    """逐叶单次变更须与独立部署和所有四个 M 摘要吻合。

    Args:
        ordinal: 本次变化的唯一叶。
        deployment_sha: 独立重算的新部署摘要。
        activation_shas: 原四位图顺序的新摘要。
    Returns:
        无。
    Raises:
        AssertionError: 任一变更未按原域进入部署及 M。
    """
    deployment = registry.StaticDeploymentRegistryV1(_leaves(ordinal)).deployment_sha256
    assert deployment.hex() == deployment_sha and deployment != _DEPLOYMENT_SHA
    for bitmap, expected in enumerate(activation_shas):
        manifest = registry.StaticActivationRegistryV1(_SCHEMA_SHA, _HANDLER_SHA, deployment, bitmap).manifest_sha256
        assert manifest.hex() == expected and manifest.hex() != _ACTIVATION_VECTORS[bitmap][2]


def test_deployment_and_activation_inputs_are_closed() -> None:
    """覆盖缺、额外、重排、跨路径和类型失配等全部外部前像入口。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 无效前像被接受。
    """
    leaves = _leaves()
    for invalid in (leaves[:-1], (*leaves, leaves[0]), (leaves[1], leaves[0], *leaves[2:]), (leaves[0], *leaves[:-1])):
        with pytest.raises(registry.HostStoreStaticDeploymentRegistryError, match=_DEPLOYMENT_ERROR):
            registry.StaticDeploymentRegistryV1(invalid)
    for ordinal in (False, 0, 11):
        with pytest.raises(registry.HostStoreStaticDeploymentRegistryError, match=_DEPLOYMENT_ERROR):
            registry.measure_static_deployment_leaf_v1(ordinal, b"leaf")
    for change in (
        {"canonical_path": "dayu/host/../host/host_store_schema.py"},
        {"canonical_path": "dayu/packaging/host_store_v3/receipt_archive.py"},
        {"leaf_kind": "STATIC_SCHEMA_FENCE"}, {"artifact_version": 2}, {"artifact_version": True},
        {"preimage_sha256": b"too-short"}, {"leaf_sha256": b"too-short"},
    ):
        with pytest.raises(registry.HostStoreStaticDeploymentRegistryError, match=_DEPLOYMENT_ERROR):
            replace(leaves[0], **change)
    for bitmap in (-1, 4, False):
        with pytest.raises(registry.HostStoreStaticActivationRegistryError, match=_ACTIVATION_ERROR):
            registry.StaticActivationRegistryV1(_SCHEMA_SHA, _HANDLER_SHA, _DEPLOYMENT_SHA, bitmap)
    with pytest.raises(registry.HostStoreStaticActivationRegistryError, match=_ACTIVATION_ERROR):
        registry.StaticActivationRegistryV1(_SCHEMA_SHA, b"truncated", _DEPLOYMENT_SHA, 0)


def test_installed_registry_ignores_downstream_bytes_and_detects_static_change(
    installation: tuple[Path, registry.StaticDeploymentRootV1],
) -> None:
    """只观察真实十叶且要求独立已经冻结的全量摘要。

    Args:
        installation: 临时物理目录与精准绑定目录证明。
    Returns:
        无。
    Raises:
        AssertionError: 非原安装被接受，或 receipt 下游意外进入身份。
    """
    root, proof = installation
    initial = registry.measure_installed_static_deployment_registry_v1(proof, expected_deployment_sha256=_DEPLOYMENT_SHA)
    assert initial.leaves == _leaves() and initial.canonical_bytes == _DEPLOYMENT_CBOR
    for downstream in (
        "dayu/packaging/host_store_v3/receipt_archive.py",
        "dayu/packaging/host_store_v3/receipt_fixture_registry.py",
        "dayu/packaging/host_store_v3/runtime_handler_registry.py",
    ):
        (root / downstream).write_bytes(b"changed downstream content\0\xaa")
        assert registry.measure_installed_static_deployment_registry_v1(
            proof, expected_deployment_sha256=_DEPLOYMENT_SHA,
        ) == initial
    (root / _GOLDEN_LEAVES[0][2]).write_bytes(_seed_bytes(_GOLDEN_LEAVES[0][2], mutated=True))
    with pytest.raises(registry.HostStoreStaticDeploymentRegistryError, match=_DEPLOYMENT_ERROR):
        registry.measure_installed_static_deployment_registry_v1(proof, expected_deployment_sha256=_DEPLOYMENT_SHA)


def test_partial_current_checkout_has_no_usable_deployment_identity() -> None:
    """当前受控源码树没有完整部署前像，合成 expected 也无法补齐。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 阶段文件集合漂移，或不完整部署前像被接受。
    """
    checkout = Path(__file__).resolve().parents[2]
    assert all((checkout / path).is_file() for _, _, path, _, _ in _GOLDEN_LEAVES[:6])
    assert not any((checkout / path).exists() for _, _, path, _, _ in _GOLDEN_LEAVES[6:])
    with pytest.raises(registry.HostStoreStaticDeploymentRegistryError, match=_DEPLOYMENT_ERROR):
        registry.measure_installed_static_deployment_registry_v1(
            _sample_identity(checkout), expected_deployment_sha256=_DEPLOYMENT_SHA,
        )


@pytest.mark.parametrize("mode", ("missing", "symlink", "hardlink", "directory", "parent_alias", "wrong_root", "wrong_hash"))
def test_installed_registry_rejects_wrong_identity(
    installation: tuple[Path, registry.StaticDeploymentRootV1], mode: str,
) -> None:
    """用合成树的真实 inode 异常拒绝别名、意外类型及错误安装证明。

    Args:
        installation: 临时物理目录与精准绑定目录证明。
        mode: 一项要触发的故障。
    Returns:
        无。
    Raises:
        AssertionError: 不安全路径被测成有效静态集合。
    """
    root, proof = installation
    first = root / _GOLDEN_LEAVES[0][2]
    expected = _DEPLOYMENT_SHA
    if mode == "wrong_root":
        proof = replace(proof, inode=proof.inode + 1)
    elif mode == "wrong_hash":
        expected = _DEPLOYMENT_SHA[:31]
    elif mode == "parent_alias":
        directory = first.parent
        moved = directory.with_name("host-moved")
        directory.rename(moved)
        directory.symlink_to(moved, target_is_directory=True)
    else:
        outside = root / "original-held-synthetic-leaf"
        first.rename(outside)
        if mode == "symlink":
            first.symlink_to(outside)
        elif mode == "hardlink":
            os.link(outside, first)
        elif mode == "directory":
            first.mkdir()
    with pytest.raises(registry.HostStoreStaticDeploymentRegistryError, match=_DEPLOYMENT_ERROR):
        registry.measure_installed_static_deployment_registry_v1(proof, expected_deployment_sha256=expected)


@pytest.mark.parametrize("fault", (
    "early_leaf", "earlier_path", "root", "root_restore", "directory_restore", "shrink_last", "grow_last", "read_error",
))
def test_installed_registry_rechecks_previous_fds_after_last_read(
    installation: tuple[Path, registry.StaticDeploymentRootV1], monkeypatch: pytest.MonkeyPatch, fault: str,
) -> None:
    """在真实最后叶读取期间修改原文件或路径，证明整组复验拒绝漂移。

    Args:
        installation: 临时物理目录与精准绑定目录证明。
        monkeypatch: 拦截一次真实 read 来稳定触发指定切点。
        fault: 要到达的真实文件、目录替换或底层错误。
    Returns:
        无。
    Raises:
        AssertionError: 未触发切点或读回漏掉早先叶变化。
    """
    root, proof = installation
    first = root / _GOLDEN_LEAVES[0][2]
    last = root / _GOLDEN_LEAVES[-1][2]
    last_inode = last.stat().st_ino
    original_read = os.read
    fired: list[str] = []

    def read(fd: int, size: int) -> bytes:
        """在同一真实叶 FD 上触发一次受控本地变更。

        Args:
            fd: 生产测量已经打开的物理描述符。
            size: 本次生产读取上界。
        Returns:
            原始读取得到的字节。
        Raises:
            OSError: 选中的真实读取失败模拟。
        """
        if not fired and os.fstat(fd).st_ino == last_inode:
            fired.append(fault)
            if fault == "early_leaf":
                first.write_bytes(b"=" * first.stat().st_size)
            elif fault == "earlier_path":
                first.rename(first.with_suffix(".saved"))
                first.write_bytes(_seed_bytes(_GOLDEN_LEAVES[0][2]))
            elif fault == "root":
                root.rename(root.with_name("previous-install"))
                root.mkdir()
            elif fault in ("root_restore", "directory_restore"):
                target = root if fault == "root_restore" else first.parent
                old = target.stat()
                moved = target.with_name("temporary-generation")
                target.rename(moved)
                moved.rename(target)
                restored = target.stat()
                assert restored.st_ino == old.st_ino and restored.st_ctime_ns != old.st_ctime_ns
            elif fault == "shrink_last":
                last.write_bytes(b"")
            elif fault == "grow_last":
                last.write_bytes(last.read_bytes() + b"!")
            else:
                raise OSError("synthetic read fault")
        return original_read(fd, size)

    monkeypatch.setattr(registry.os, "read", read)
    with pytest.raises(registry.HostStoreStaticDeploymentRegistryError, match=_DEPLOYMENT_ERROR) as failure:
        registry.measure_installed_static_deployment_registry_v1(proof, expected_deployment_sha256=_DEPLOYMENT_SHA)
    assert fired == [fault] and failure.value.__suppress_context__ == (fault == "read_error")


def test_install_lexical_root_and_abi_exact_types(
    installation: tuple[Path, registry.StaticDeploymentRootV1],
) -> None:
    """错误根路径表示和互换容器在打开安装前拒绝。

    Args:
        installation: 临时物理目录与精准绑定目录证明。
    Returns:
        无。
    Raises:
        AssertionError: 不精确类型或别名通过。
    """
    root, proof = installation
    for alias in ("relative/path", str(root) + "/", "/" + str(root), f"{root}/.", f"{root}/..", f"{root}/bad\0name"):
        with pytest.raises(registry.HostStoreStaticDeploymentRegistryError, match=_DEPLOYMENT_ERROR):
            replace(proof, canonical_root=alias)
    with pytest.raises(registry.HostStoreStaticDeploymentRegistryError, match=_DEPLOYMENT_ERROR):
        replace(proof, inode=True)
    with pytest.raises(registry.HostStoreStaticDeploymentRegistryError, match=_DEPLOYMENT_ERROR):
        registry.measure_static_deployment_leaf_v1(1, cast(bytes, bytearray(b"bad type")))


def test_installed_large_file_matches_pure_leaf_without_pinning_metadata(
    installation: tuple[Path, registry.StaticDeploymentRootV1],
) -> None:
    """独立对比跨多个 read 区段及空文件的实读/纯字节一致性。

    Args:
        installation: 临时物理文件集。
    Returns:
        无。
    Raises:
        AssertionError: 分块影响了字节身份。
    """
    root, proof = installation
    payloads = (b"p\0\xff" * 50_000, b"")
    leaves = list(_leaves())
    for index, raw in enumerate(payloads):
        (root / _GOLDEN_LEAVES[index][2]).write_bytes(raw)
        leaves[index] = registry.measure_static_deployment_leaf_v1(index + 1, raw)
    expected = registry.StaticDeploymentRegistryV1(tuple(leaves))
    assert registry.measure_installed_static_deployment_registry_v1(
        proof, expected_deployment_sha256=expected.deployment_sha256,
    ) == expected



@pytest.mark.parametrize("role", ("root", "relative_directory", "leaf"))
def test_installed_binding_requires_exact_spelling_on_aliasing_filesystems(
    installation: tuple[Path, registry.StaticDeploymentRootV1], role: str,
) -> None:
    """原目录项拼写是身份，即使底层文件系统按别名可成功打开。

    Args:
        installation: 临时合成安装集。
        role: 测试绝对根、相对祖先或文件名。
    Returns:
        无。
    Raises:
        AssertionError: 大小写别名被当成 exact 安装路径。
    """
    root, proof = installation
    if role == "root":
        proof = replace(proof, canonical_root=str(root.with_name(root.name.upper())))
    else:
        first = root / _GOLDEN_LEAVES[0][2]
        target = first.parent if role == "relative_directory" else first
        alias = target.with_name(target.name.upper())
        target.rename(alias)
        assert alias.name in os.listdir(alias.parent) and target.name not in os.listdir(alias.parent)
        if target.exists():
            assert target.stat().st_ino == alias.stat().st_ino
    with pytest.raises(registry.HostStoreStaticDeploymentRegistryError, match=_DEPLOYMENT_ERROR):
        registry.measure_installed_static_deployment_registry_v1(proof, expected_deployment_sha256=_DEPLOYMENT_SHA)


def test_original_root_location_is_checked_after_final_leaf(
    installation: tuple[Path, registry.StaticDeploymentRootV1], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实最后叶复验完成后才移动原根，持有旧 FD 仍须拒绝。

    Args:
        installation: 临时合成安装集。
        monkeypatch: 薄封原真实复核函数以固定物理换位切点。
    Returns:
        无。
    Raises:
        AssertionError: 最后一次叶后仍接受已移动原根。
    """
    root, proof = installation
    original = registry._verify_entry
    last_leaf_name = Path(_GOLDEN_LEAVES[-1][2]).name
    checked: list[int] = []

    def verify_then_move(entry: registry._BoundEntry) -> None:
        """只在最后叶的第三次物理复验后移动同一根。

        Args:
            entry: 生产真实验证的目录项。
        Returns:
            无。
        Raises:
            OSError 或 HostStoreStaticDeploymentRegistryError: 文件或真实复核失败。
        """
        original(entry)
        if entry.name == last_leaf_name:
            checked.append(entry.fd)
            if len(checked) == 3:
                moved = root.with_name("moved-exact-root")
                root.rename(moved)
                assert moved.stat().st_ino == proof.inode

    monkeypatch.setattr(registry, "_verify_entry", verify_then_move)
    with pytest.raises(registry.HostStoreStaticDeploymentRegistryError, match=_DEPLOYMENT_ERROR):
        registry.measure_installed_static_deployment_registry_v1(proof, expected_deployment_sha256=_DEPLOYMENT_SHA)
    assert len(checked) == 3 and len(set(checked)) == 1
