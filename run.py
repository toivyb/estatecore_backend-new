from dotenv import load_dotenv
import os
from estatecore_backend import create_app

# Load environment variables from .env file
if os.path.exists('.env'):
    load_dotenv()

app = create_app()

if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    # Only this computer can reach the API by default: the web app server (and the Cloudflare tunnel) forward to it
    # locally. Set BACKEND_HOST=0.0.0.0 only if something on your network must call the API directly.
    host = os.getenv("BACKEND_HOST", "127.0.0.1")
    if os.getenv("FLASK_ENV", "development") != "development":
        from waitress import serve        # production server (works on Windows); never the debug server
        print(f"EstateCore API (production) on http://{host}:{port}", flush=True)
        serve(app, host=host, port=port, threads=int(os.getenv("WAITRESS_THREADS", "8")))
    else:
        debug = os.getenv("FLASK_DEBUG") == "1"  # never on by default: the debugger allows remote code execution
        app.run(host=host, port=port, debug=debug)
