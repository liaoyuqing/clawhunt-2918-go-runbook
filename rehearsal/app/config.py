"""运行期配置：所有配置项只从环境变量读取，不在代码里写死地址或口令。"""

import os


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError(f"missing required environment variable: {name}")
    return value


class Settings:
    def __init__(self) -> None:
        self.db_url = env("CLAW_DB_URL")
        self.redis_url = env("CLAW_REDIS_URL")
        self.build_tag = env("CLAW_BUILD_TAG", "dev")
        self.role = env("CLAW_ROLE", "trial")
        self.secret_key = env("CLAW_SECRET_KEY", "local-rehearsal-only")
        self.probe_token = env("CLAW_PROBE_TOKEN", "probe-local")
        self.token_ttl_seconds = int(env("CLAW_TOKEN_TTL", "3600"))


settings = Settings()
