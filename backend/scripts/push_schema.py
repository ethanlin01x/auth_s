import asyncio
import sys
from pathlib import Path

from app.core.config import get_settings
from app.spicedb.client import create_spicedb_client, write_spicedb_schema

DEFAULT_SCHEMA_PATH = Path(__file__).resolve().parents[2] / "spicedb" / "schema.zed"


async def main(schema_path: Path) -> None:
    if not schema_path.exists():
        raise FileNotFoundError(f"SpiceDB schema file not found: {schema_path}")

    schema_text = schema_path.read_text(encoding="utf-8")
    settings = get_settings()
    client = create_spicedb_client(settings)
    await write_spicedb_schema(client, schema_text)
    print(f"Successfully pushed SpiceDB schema from {schema_path} to {settings.spicedb_endpoint}")


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SCHEMA_PATH
    asyncio.run(main(target))
