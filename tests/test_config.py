"""配置、DPAPI 与白名单。"""

from maapetit_bot import settings


def test_secret_roundtrip():
    encrypted = settings.encrypt_secret("test-secret-value-123")
    assert encrypted != "test-secret-value-123"
    assert settings.decrypt_secret(encrypted) == "test-secret-value-123"


def test_secret_encrypted_twice_is_stable():
    once = settings.encrypt_secret("abcdef123456")
    twice = settings.encrypt_secret(once)
    assert once == twice
    assert settings.decrypt_secret(twice) == "abcdef123456"


def test_mask_secret():
    assert settings.mask_secret("abcdef1234").endswith("1234")
    assert settings.mask_secret("abcdef1234").startswith("••")


def test_whitelist_openid_and_qq():
    cfg = settings.Config()
    cfg.whitelist = ["openid:abc123", "12345678"]
    assert cfg.is_allowed(openid="abc123")
    assert not cfg.is_allowed(openid="zzz")
    assert cfg.is_allowed(qq="12345678")
    assert not cfg.is_allowed()  # 空白名单/空身份一律拒绝


def test_whitelist_add_remove():
    cfg = settings.Config()
    assert cfg.add_whitelist("openid:x1")
    assert not cfg.add_whitelist("openid:x1")
    assert cfg.remove_whitelist("openid:x1")
    assert cfg.whitelist == []


def test_config_store_roundtrip(temp_home):
    store = settings.ConfigStore()
    cfg = store.load()
    cfg.host_path = str(temp_home / "host")
    cfg.qq.appid = "1020000"
    cfg.qq.set_secret("very-secret")
    cfg.add_whitelist("openid:u1")
    cfg.ui.report_time = "09:15"
    cfg.daily_report_sent_on = "2026-12-15"
    store.save(cfg)

    again = settings.ConfigStore()
    loaded = again.load()
    assert loaded.host_path.endswith("host")
    assert loaded.qq.secret == "very-secret"
    assert loaded.whitelist == ["openid:u1"]
    assert loaded.ui.report_time == "09:15"
    assert loaded.daily_report_sent_on == "2026-12-15"
    raw = again.path.read_text(encoding="utf-8")
    assert "very-secret" not in raw or raw.count("very-secret") == 0


def test_validate_host_path(host_path):
    ok, detail = settings.validate_host_path(str(host_path))
    assert ok, detail
    bad, msg = settings.validate_host_path(str(host_path / "not-exist"))
    assert not bad and "不存在" in msg


def test_normalize_host_path():
    assert settings.normalize_host_path(' "E:/buff//maapetit" ').endswith("maapetit")
    assert "/" not in settings.normalize_host_path("E:/buff/maapetit")
