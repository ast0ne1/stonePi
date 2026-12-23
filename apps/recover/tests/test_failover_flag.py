"""Recover reads what the failover flag says, not just whether the file is there."""
from app import main


def test_failover_flag(tmp_path, monkeypatch):
    flag = tmp_path / "failover"
    monkeypatch.setattr(main, "FAILOVER_FLAG", flag)
    assert main._failover_on() is False
    flag.write_text("on\n")
    assert main._failover_on() is True
    flag.write_text("off\n")
    assert main._failover_on() is False
