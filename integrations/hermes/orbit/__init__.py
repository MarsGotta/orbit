"""Install the Orbit messaging platform in this Hermes profile."""

from .adapter import OrbitAdapter, configured


def register(ctx):
    ctx.register_platform(
        name="orbit",
        label="Orbit",
        adapter_factory=lambda config: OrbitAdapter(config, ctx),
        check_fn=lambda: True,
        validate_config=lambda _config: configured(),
        allowed_users_env="ORBIT_ALLOWED_USERS",
        allow_update_command=False,
    )
