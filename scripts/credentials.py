"""Print admin token privately to the local terminal; never put it in verification logs."""
from pulsewatch.config import Config
print(Config.load().admin_token)
