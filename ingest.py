import asyncio
import logging

from rag import build_index

logging.basicConfig(level=logging.INFO)

if __name__ == "__main__":
    asyncio.run(build_index())
