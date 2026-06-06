import asyncio
from google import genai
from google.genai import types

async def main():
    print(dir(types.ServerContent))

asyncio.run(main())
