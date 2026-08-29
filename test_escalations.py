import asyncio
from routers.hospital import api_get_escalations

async def test():
    res = await api_get_escalations()
    print("Result:")
    print(res)

if __name__ == '__main__':
    asyncio.run(test())
