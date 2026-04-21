import asyncio

from worker.consumer import app

if __name__ == "__main__":
    asyncio.run(app.run())
