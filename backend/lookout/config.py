from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    privy_app_id: str = Field(default="", pattern=r"^[a-zA-Z0-9_-]*$")
    database_url: str = "sqlite:///./lookout.sqlite3"
    frontend_origin: str = "http://127.0.0.1:5173"
    public_api_origin: str = ""
    sepolia_rpc_url: str = "https://ethereum-sepolia-rpc.publicnode.com"
    hedera_testnet_rpc_url: str = "https://testnet.hashio.io/api"
    hedera_mainnet_rpc_url: str = "https://mainnet.hashio.io/api"
    sandbox_image: str = "lookout-agent:local"
    opencode_runtime_url: str = ""
    opencode_runtime_token: str = ""
    lookout_opencode_state_dir: Path = Path(".lookout/opencode")
    lookout_secrets_transport_key_file: str = ""
    lookout_secrets_key: SecretStr = SecretStr("")
    lookout_managed_models: bool = False
    openai_api_key: SecretStr = SecretStr("")
    agent_min_check_seconds: int = Field(default=300, ge=1)
    lookout_telegram_bot_token: SecretStr = SecretStr("")
    lookout_telegram_bot_username: str = Field(default="", pattern=r"^(?:[A-Za-z0-9_]{5,32})?$")
    lookout_telegram_webhook_secret: SecretStr = SecretStr("")
    lookout_telegram_encryption_key: SecretStr = SecretStr("")
    lookout_hedera_vault_manifest: str = ""
    lookout_hedera_broadcaster_key: SecretStr = SecretStr("")
    lookout_hedera_delegated_key: SecretStr = SecretStr("")
    lookout_agent_signer_seed: SecretStr = SecretStr("")
    lookout_x402_executor_id: str = ""
    lookout_x402_facilitator_url: str = Field(
        default="", pattern=r"^(?:http://(?:127\.0\.0\.1|lookout-x402):9402)?$",
    )

    @property
    def runtime_configured(self) -> bool:
        return self.lookout_managed_models or bool(self.opencode_runtime_url and self.opencode_runtime_token)
