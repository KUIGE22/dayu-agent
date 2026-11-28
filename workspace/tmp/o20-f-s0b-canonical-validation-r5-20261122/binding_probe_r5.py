"""R5：fresh Python 普通加载现有测试定义，仅读取 caller 的真实模块来源。"""
from __future__ import annotations
from hashlib import sha256
from importlib.machinery import PathFinder
import json
import os
from pathlib import Path
import sys

W=Path('/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp/O16-O20-Independent-F-S0b-worktree-20261122')
SOURCE=Path(__file__).parent
TEST=W/'tests/services/test_o20_f_record_store.py'
PIN='e9e581291588f8a84c184e3cd84402d4dd2b559140862f2e26a372cdecf36abc'
# -P 保留显式PYTHONPATH，排除script父目录自动注入；先仅以README两路径解析。
assert sys.flags.safe_path
DECLARED=[str(W/'dayu/services'),str(SOURCE)]
assert os.environ['PYTHONPATH'].split(os.pathsep)==DECLARED
assert sys.path[:2]==DECLARED
RESOLVED=PathFinder.find_spec('s0b_validation_controller',DECLARED)
assert RESOLVED is not None and RESOLVED.origin==str(SOURCE/'s0b_validation_controller.py')
# 唯一附加路径是现有测试定义目录；不添加旧 helper、不修改 sys.modules 或模块属性。
sys.path.insert(0,str(TEST.parent))
import test_o20_f_record_store as actual_test


def main() -> int:
    """无参数；检查自然 import 的 h/WORK/body；不调用 fixture、execute、run 或测试。"""
    h=actual_test.h
    canonical=SOURCE/'s0b_validation_controller.py'
    paths=[str(W/'dayu/services'),str(SOURCE)]
    spec=PathFinder.find_spec('s0b_validation_controller',paths)
    assert spec is not None and spec.origin==str(canonical)
    assert h.__spec__ is not None and h.__spec__.origin==str(canonical)
    assert h.__name__=='s0b_validation_controller' and h.__file__==str(canonical)
    assert actual_test.__file__==str(TEST)
    assert h.WORK==SOURCE and h.W==W and h.HARVEST_SECONDS==1.0
    assert h.execute.__module__=='s0b_validation_controller'
    assert h.execute.__code__.co_filename==str(canonical)
    assert sha256(canonical.read_bytes()).hexdigest()==PIN
    assert sha256(TEST.read_bytes()).hexdigest()=='d7765f9b329a604fb7717af66378ae91b3b7fb7e660050d1d46fa218581b8f19'
    assert 'dayu.services' not in sys.modules
    print(json.dumps({'kind':'S0b-R5-actual-test-caller-provenance','PID':os.getpid(),'argv':sys.argv,'cwd':os.getcwd(),'executable':sys.executable,'version':sys.version,'safe_path':sys.flags.safe_path,'implicit_script_parent_excluded':True,'resolver_checked_before_test_import':True,'actual_sys_path':sys.path,'documented_resolver_paths':paths,'test_definition_import_path_added':str(TEST.parent),'actual_test_file':actual_test.__file__,'actual_test_globals_h_module':h.__name__,'actual_test_globals_h_file':h.__file__,'spec_origin':h.__spec__.origin,'resolver_origin':spec.origin,'body_sha256':sha256(canonical.read_bytes()).hexdigest(),'execute_module':h.execute.__module__,'execute_code_filename':h.execute.__code__.co_filename,'WORK':str(h.WORK),'W':str(h.W),'HARVEST_SECONDS':h.HARVEST_SECONDS,'probe_calls_fixture_execute_run_pytest_ACL_coverage':False,'Service_package_loaded':False,'PYTHONPATH':os.environ['PYTHONPATH']},ensure_ascii=True,indent=2))
    return 0

if __name__=='__main__':raise SystemExit(main())
