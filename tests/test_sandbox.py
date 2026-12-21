from atlas.sandbox.subprocess_backend import SubprocessSandbox


def make(tmp_path, handler=None):
    s = SubprocessSandbox(str(tmp_path / "sbx"), handler or (lambda op, payload: None))
    s.start()
    return s


def test_policy_blocks_escape(tmp_path):
    s = make(tmp_path)
    try:
        assert "policy" in s.execute("import os\nprint(os.getcwd())").error
        assert "policy" in s.execute("open('/etc/passwd').read()").error
        assert "policy" in s.execute("print((1).__class__.__mro__)").error
        assert "policy" in s.execute("__import__('socket')").error
        r = s.execute("import re\nprint(len(re.findall(r'\\d+', 'a1b2')))\nanswer['content']='ok'\nanswer['ready']=True")
        assert r.ok and r.stdout.strip() == "2" and r.answer["ready"] is True
    finally:
        s.close()


def test_timeout_and_output_cap(tmp_path):
    s = make(tmp_path)
    try:
        r = s.execute("while True:\n    pass", timeout=0.5)
        assert r.timed_out
        s2 = make(tmp_path / "second")
        try:
            r2 = s2.execute("print('x' * 50000)")
            assert r2.ok and len(r2.stdout) == 12000 and set(r2.stdout) == {"x"}
        finally:
            s2.close()
    finally:
        s.close()
