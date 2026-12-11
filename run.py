"""Launch SmartShopping — Multi-Retailer Arbitrage, Pricing & Order Fulfillment Portal."""

import os
import uvicorn


def main() -> None:
    host = os.getenv("SMARTSHOPPING_HOST", "127.0.0.1")
    port = int(os.getenv("SMARTSHOPPING_PORT", "8010"))
    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=True,
    )


if __name__ == "__main__":
    main()
