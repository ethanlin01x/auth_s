import os

# Deterministic bootstrap admin for tests, independent of any local backend/.env.
# Environment variables take precedence over the .env file in pydantic-settings.
os.environ["DEFAULT_ADMIN_USERNAME"] = "admin"
os.environ["DEFAULT_ADMIN_PASSWORD"] = "test-admin-password"
