"""准入显式候选 Alembic 图，并绑定实际受控源码的四份摘要。"""

from hashlib import sha256
import os
from pathlib import Path
import sys
from types import CodeType, FunctionType

from alembic.script import ScriptDirectory
from alembic.util import CommandError

from dayu.investment.storage.migrations import (
    _f0_alembic_operation,
    _f0_correlation_v2,
    _f0_install_authority,
    _f0_installed_receipt,
    _f0_parent_security,
    _f0_reconcile_install,
    _f0_upgrade_ddl,
)
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline import (
    _DIRECTORY_FLAGS,
    _assert_loaded_function_namespace,
    _assert_loaded_functions,
    _file_identity,
    _read_frozen_source,
    _same_function_code,
    assert_historical_migration_scripts,
)
from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_migration_attempt import F0MigrationAttemptSources
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION

_PROFILE = "shadow_f0"
_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_DIRECTORY = Path(__file__).resolve().parent
_EXTENSION = _DIRECTORY / "f0_versions"
_REVISION_FILE = _EXTENSION / f"{_F0_REVISION}.py"
_CONTEXT_MANAGERS = {
    "_f0_alembic_operation.py": ("f0_alembic_operation",),
    "_f0_migration_attempt.py": ("_attempt_directory",),
    "_migration_authority_anchor.py": ("open_authority_anchor",),
    "_f0_extension_scope.py": ("declared_f0_extension_scope",),
}

# 每项为相对路径、冻结字节数和 SHA-256，按逻辑使用顺序绑定至尝试文件。
_ENVIRONMENT: tuple[tuple[str, int, str], ...] = (
    ("env.py", 14683, "9a56780d5f08bd949f9af4c7005cdb81d4392c963f3927a6523af97a14e4f296"),
    ("_f0_alembic_admission.py", 8761, "f7e57af3657280b0048f4d395acba4db7a0f3a6620b6de56f2b7f81986a2e8fc"),
    ("_migration_lock.py", 6907, "5ad4ce4590f277d77f57c073a585e6526fb870a2b370f35e1a0070bc24776dd9"),
)
_CALLBACK: tuple[tuple[str, int, str], ...] = (
    ("f0_versions/0010_agent_run_outcomes.py", 1010, "157bb9756033af43e8debac0b73e24e700e36dbd739c989dc45df03f64f8b9ae"),
    ("f0_versions/__init__.py", 68, "ebd069f5c0ac5e01d647b51836452c2ade0705acc5d6c949a640d740523df13d"),
    ("_f0_alembic_operation.py", 13447, "2807e09593d12818474a99cd1ddf207e432cc314d70a6ac9c06b7b9e9cf26fd5"),
    ("_f0_install_authority.py", 12586, "58095cfe2c31279218c58a30c9753787cbb36d80cdf899f05830618a97fdae3b"),
    ("_f0_prepare_migration_attempt.py", 9372, "8f0b8e11710796c067fa647a9b18aacd9abeee34bc9dac3f9320f34d0ac3043b"),
    ("_f0_migration_attempt.py", 27019, "d78394bb04b924305070076149a8ee86e0520edeb544024bf253e85d667b1bf9"),
    ("_f0_migration_preimage.py", 8041, "23148f8c11f84e22080c71de56b16327d89bfaf2a9ece05871fbd545fc6824f5"),
    ("_f0_reconcile_install.py", 5964, "51a59720a567deee913575c6f3226c53afcdca3ff2c4e287118224041a58fa88"),
    ("_f0_retire_authority.py", 15968, "c88be7c9c86f927d2d6e8faf3626a00c7ba0748086e7efdef313bd466cde68b4"),
    ("_migration_authority_history.py", 15934, "2a15998564f270aeba99a73d5ad6742a033b9a35a855cfab1aee6ebe7f935511"),
    ("_migration_authority_carrier.py", 18863, "2890881b997b16e84ff41a2ece1c0f4d32da59b3993bbc4c2dffd083979aec39"),
    ("_migration_authority_provision.py", 8728, "03a727e8a3946e61f7d0e7816fff1f644edb442d62d1fa9f9ad3f4e7872b916f"),
    ("_migration_authority_anchor.py", 11383, "0e6e1209f1ec469b9a2eb3eb05f72933666ecb85fa32a03282ac5a8f06d49b01"),
    ("_migration_authority_catalog.py", 13065, "2a37123eb8134592f90be591d9b3000f9c960911aeac8f4a898ab965b2f6a193"),
    ("_migration_authority_roles.py", 13219, "c01325d77b17761a708aad2fea3a386122d412eecd0252beb34c47c2fb2ab0ca"),
)
_ORACLE: tuple[tuple[str, int, str], ...] = (
    ("_f0_empty_start.py", 5185, "b43a26f2ef613122378d7213c7da4d3e5eb56965b6f37ff1a65cee1ee6f4e01c"),
    ("_f0_reup_0006.py", 16470, "e870c515a92d199573d56c3f01906bb5468c7e53ab777ee2b5e1155b1db3019c"),
    ("_f0_reup_0007.py", 5381, "6b1d998da461a5ab826674b78d042b66ddb8f6db26ea03945c521442c29338fb"),
    ("_f0_retained_0006.py", 12769, "5562aeafe2b6536c93ddc431988dc4e8b1e37de8213f3811348169be983d4149"),
    ("_f0_retained_0007.py", 9035, "e8848b2e655dc165959ee9531a21c404ad33ddc0e473dbe0562c5934f1a3ee29"),
    ("_f0_baseline.py", 26575, "a867f8e6d8857f9ddfe7a8ab7ae559b74adf6687d5990fbc73d5fa691bf34237"),
    ("_f0_baseline_acl.py", 11644, "363b9f03fd5b76c99741b449d7fc7b4d5ade29d41c77676a814925f4ec5d153e"),
    ("_f0_baseline_acl_expected.py", 2548, "56a4919149539a7996053ab11c5a4f46ca6cba864e1d235be50b607fec5f3aed"),
    ("_f0_baseline_columns.py", 19792, "d4de8395987599c1ae18452859a8b5bc69f29051d4d7de8ded28a60b1c09b4c5"),
    ("_f0_baseline_early_keys.py", 62246, "3bb0882b927244927c3755745d6535a792666e9f93d43659aa4f0be532658967"),
    ("_f0_baseline_keys.py", 10345, "49deba72a33f4bc4095a45a144c6bf52b0a6c6dc0fe4eeae2308ef92f1cad940"),
    ("_f0_baseline_later_checks.py", 20285, "7764066775283326dee2a7223020dbaa2695678ce13527e03e8b5ce3e1934f75"),
    ("_f0_baseline_later_columns.py", 7831, "8450072fb1bb36de350f279699bfa6be4e1e8a1d0a48adf6aa43f94cba2fd1e0"),
    ("_f0_baseline_later_keys.py", 16397, "1a8c73b6f7265b1083b0b94815f05b3595124e08a7cdb28f8735f9cb6189bbc6"),
    ("_f0_baseline_policies.py", 3130, "9a2dac024a9845efcc8e115ce974bbf22902f224391b66d9cd02ed593a5d86d0"),
    ("_f0_baseline_receipt.py", 10452, "53f44fd542f47009d9229a952fbd7ba77290009677071e74bdacc05be0fcfda9"),
    ("_f0_baseline_relations.py", 17463, "90f51db812519ac6584a1da6c07103aec3007d5b45916d38b354174a37eac40e"),
    ("_f0_baseline_routine_expected.py", 8273, "299777c0ba4e41f0713f12b6f88ac709265d81a5e7ad6e14fab53ade053811f6"),
    ("_f0_baseline_routines.py", 8227, "26bc6a132e10d46fd4877024c2efe2d3795fa2ef8c0c9b8af91657c2d94b6343"),
    ("_f0_arc_slots.py", 18277, "f95ec6ee5ea495efccfc3f33c94d5c24cad92b7bc1a553007b0bab961f8cbd86"),
    ("_f0_installed_arc.py", 19484, "d4a480264aa900e5d265cd89b5bdd216ad668875d1c00703d941f5829ffabc65"),
    ("_f0_installed_receipt.py", 19580, "559056cfe98a5ae7597b3f9ae56680670dcfcceffffba2225812371a7d50c399"),
    ("_f0_outcome_catalog.py", 31034, "a97bd762cd3db12f21ef6e2681376a8e79c2978340f4855c37bd66b65b1c5f20"),
    ("_f0_retired_endpoint.py", 6925, "196a98a6aadebd6c144b51ca864eb6a5ef57c791c1297b97037fc8375a78da2b"),
    ("_f0_extension_manifest.py", 7514, "7c6f22996e9eaa1e91e38c2d2ce40dc8e49ce413e259ccb0aefd19684554a566"),
    ("_f0_extension_catalog.py", 17044, "de672c673baf1481e150a3ee477d9f44f99926fb538bacd73c88c9e41252f1dc"),
    ("_f0_extension_scope.py", 12429, "cc3cef989b692faffb0f33e2d21b5fc969a491c30a75dcbb922708788722cdf4"),
)
_BODY: tuple[tuple[str, int, str], ...] = (
    ("_f0_upgrade_ddl.py", 5589, "6773bcfeb626503839e384c14042156eee19fe2b03420d825a73536afcc3fc1f"),
    ("_f0_inverse_ddl.py", 14146, "e3c6b67bdc3394b09aad2b5dc9d1f4d1e8d2a2941f308d71865ccdb2f03316d5"),
    ("_f0_inverse_preflight.py", 2302, "461cf109dcce704ca2100704ed0a3debc4a8d935a4af6b95da66a4c246476c66"),
    ("_f0_outcome_v1_sql.py", 54262, "1e5e69361492e2f4ef2b492c37f9bcf235a3366a1bbf738750c3fc267ecc2cbf"),
    ("_f0_outcome_schema.py", 12453, "3064c5d55a26b2e5e6e624fd9fba0fbbcf0831d966d70bc33bdc9860bc07d204"),
    ("_f0_correlation_guard.py", 6511, "ddcbc504b78db1515a611929550bd0e3cc0e26748f5f08bc1e6fde69a16202ad"),
    ("_f0_correlation_schema.py", 15285, "9192a223f52775b7033cae39dc62da7596ae47304c0eab95dcfebfc84080a5aa"),
    ("_f0_correlation_v2.py", 27854, "5f6d416c88f834359071b2fa7baa0b65da888f8b0a92fe90ce0da3e585c13a35"),
    ("_f0_correlation_v2_sql.py", 141326, "316537fd61d07230b96acc479e5ac7fdd4104a14c7ffeab913679781e7ee1bbf"),
    ("_f0_parent_security.py", 17617, "95f386fe903048c56b4487da5b47620d4547a7057e5000137bce573897326204"),
    ("_f0_lease_release_guard.py", 5820, "ddaf477064286e18b4e58e9d28d4e2c07ab855b0e47cb8b44876bacc3d8eb640"),
    ("_f0_predecessor.py", 4747, "46959022fea5a9690e5a8060f96866adc4053bd854c266bb6106f1b1052c5ccc"),
    ("_f0_backfill.py", 6885, "8e6b0bbc156d79f0cd5eac40993c8c31724f008a129b8667ef6b381a27e6c1db"),
)


def _frozen(relative: str, size: int, digest: str) -> bytes:
    """从固定目录读取单一冻结文件，拒绝文件或目录替换。"""
    path = _DIRECTORY / relative
    fd = os.open(path.parent, _DIRECTORY_FLAGS)
    try:
        before = os.fstat(fd)
        data = _read_frozen_source(fd, path.name, size, digest)
        if _file_identity(before) != _file_identity(path.parent.stat(follow_symlinks=False)):
            raise PlatformMigrationAdmissionError(_DRIFT)
        return data
    finally:
        os.close(fd)


def _bundle(files: tuple[tuple[str, int, str], ...]) -> str:
    """按固定文件名和摘要生成一组源码的身份，文件字节有漂移时拒绝。"""
    manifest = bytearray()
    for relative, size, digest in files:
        content = _frozen(relative, size, digest)
        if "/" not in relative and relative != "env.py":
            module = sys.modules.get(f"{__package__}.{Path(relative).stem}")
            if module is None:
                raise PlatformMigrationAdmissionError(_DRIFT)
            _assert_loaded_function_namespace(
                vars(module), content, _DIRECTORY / relative,
                context_managers=_CONTEXT_MANAGERS.get(relative, ()),
            )
        manifest.extend(f"{relative} {size} {digest}\n".encode("ascii"))
    return sha256(manifest).hexdigest()


def assert_f0_alembic_environment(namespace: dict[str, JsonValue | FunctionType]) -> None:
    """核对当前 Alembic env 已加载的函数代码，拒绝与冻结文件偏离。"""
    relative, size, digest = _ENVIRONMENT[0]
    _assert_loaded_function_namespace(namespace, _frozen(relative, size, digest), _DIRECTORY / relative)


def _assert_operation_methods() -> None:
    """核对当前类的版本步骤与回调方法，拒绝旧缓存或替换。"""
    relative, size, digest = _CALLBACK[2]
    compiled = compile(
        _frozen(relative, size, digest), str(_DIRECTORY / relative), "exec", dont_inherit=True,
        optimize=sys.flags.optimize,
    )
    operation = _f0_alembic_operation.F0AlembicOperation
    body = next((code for code in compiled.co_consts if isinstance(code, CodeType) and code.co_name == operation.__name__), None)
    if body is None:
        raise PlatformMigrationAdmissionError(_DRIFT)
    for code in body.co_consts:
        if isinstance(code, CodeType):
            loaded = vars(operation).get(code.co_name)
            if (
                not isinstance(loaded, FunctionType) or loaded.__globals__ is not vars(_f0_alembic_operation)
                or not _same_function_code(loaded.__code__, code)
            ):
                raise PlatformMigrationAdmissionError(_DRIFT)


def _assert_parent_lock_only_bindings() -> None:
    """无参数。绑定实际 DDL、策略读取及 I 证据投影入口；失配时拒绝。"""
    if (
        _f0_alembic_operation.apply_f0_upgrade_ddl is not _f0_upgrade_ddl.apply_f0_upgrade_ddl
        or _f0_upgrade_ddl.read_f0_parent_lock_only_ddl is not _f0_parent_security.read_f0_parent_lock_only_ddl
        or _f0_upgrade_ddl.install_f0_parent_security is not _f0_parent_security.install_f0_parent_security
        or _f0_correlation_v2.read_f0_parent_lock_only_identities
           is not _f0_parent_security.read_f0_parent_lock_only_identities
        or _f0_upgrade_ddl.capture_f0_installed_receipt_evidence
           is not _f0_installed_receipt.capture_f0_installed_receipt_evidence
        or _f0_install_authority.capture_f0_installed_receipt_evidence
           is not _f0_installed_receipt.capture_f0_installed_receipt_evidence
        or _f0_reconcile_install.reread_f0_installed_receipt_evidence
           is not _f0_installed_receipt.reread_f0_installed_receipt_evidence
        or _f0_installed_receipt.read_f0_correlation_v2_installed
           is not _f0_correlation_v2.read_f0_correlation_v2_installed
        or _f0_installed_receipt.reread_f0_correlation_v2_installed
           is not _f0_correlation_v2.reread_f0_correlation_v2_installed
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    _f0_parent_security.read_f0_parent_lock_only_ddl()

    relative, size, digest = next(entry for entry in _BODY if entry[0] == "_f0_correlation_v2.py")
    compiled = compile(
        _frozen(relative, size, digest), str(_DIRECTORY / relative), "exec", dont_inherit=True,
        optimize=sys.flags.optimize,
    )
    witness = _f0_correlation_v2.F0CorrelationV2InstalledWitness
    name = "F0CorrelationV2InstalledWitness"
    classes = [code for code in compiled.co_consts if isinstance(code, CodeType) and code.co_name == name]
    if (
        len(classes) != 1 or witness.__name__ != name or witness.__module__ != _f0_correlation_v2.__name__
        or _f0_installed_receipt.F0CorrelationV2InstalledWitness is not witness
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    methods = [
        code for code in classes[0].co_consts if isinstance(code, CodeType) and code.co_name == "receipt_fields"
    ]
    loaded = vars(witness).get("receipt_fields")
    if (
        len(methods) != 1 or not isinstance(loaded, FunctionType)
        or loaded.__globals__ is not vars(_f0_correlation_v2)
        or not _same_function_code(loaded.__code__, methods[0])
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)


def assert_f0_alembic_sources(script: ScriptDirectory | None) -> F0MigrationAttemptSources:
    """校验真实 Alembic 的唯一候选后继及原八份迁移，返回持久操作所需源码身份。"""
    if script is None or Path(script.dir).absolute() != _DIRECTORY:
        raise PlatformMigrationAdmissionError(_DRIFT)
    try:
        if {path.name for path in _EXTENSION.iterdir() if path.suffix in {".py", ".pyc", ".pyo"}} != {
            _REVISION_FILE.name, "__init__.py",
        }:
            raise PlatformMigrationAdmissionError(_DRIFT)
        sources = F0MigrationAttemptSources(*(_bundle(group) for group in (_ENVIRONMENT, _CALLBACK, _ORACLE, _BODY)))
        _assert_operation_methods()
        _assert_parent_lock_only_bindings()
        assert_historical_migration_scripts(script, extension_path=_REVISION_FILE)
        revision = script.get_revision(_F0_REVISION)
        if (
            revision is None or revision.revision != _F0_REVISION or revision.down_revision != _PREDECESSOR
            or revision.branch_labels or revision.dependencies is not None
            or vars(revision.module).get("current_f0_alembic_operation") is not _f0_alembic_operation.current_f0_alembic_operation
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        relative, size, digest = _CALLBACK[0]
        _assert_loaded_functions(revision.module, _frozen(relative, size, digest), _REVISION_FILE)
        return sources
    except (CommandError, OSError, ValueError):
        raise PlatformMigrationAdmissionError(_DRIFT) from None
