#!/usr/bin/env python3
"""Start the 314a Screening Tool server."""

import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=8314, reload=True)
