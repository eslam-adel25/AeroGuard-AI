import os


os.environ["ENVIRONMENT"] = "test"
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["AEROGUARD_RUNTIME_PROFILE"] = "legacy"
os.environ["AEROGUARD_ALLOW_LEGACY_PROFILE"] = "1"
