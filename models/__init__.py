# models/__init__.py

from flask_sqlalchemy import SQLAlchemy  # type: ignore

# Inisialisasi db terlebih dahulu
db = SQLAlchemy()

# Impor semua model setelah db diinisialisasi agar terdaftar pada metadata SQLAlchemy
from .user import User, StaffArea
from .mws import MwsPart
from .step import MwsStep
from .customer import Customer
from .stripping import Stripping

__all__ = ["db", "User", "StaffArea", "MwsPart", "MwsStep", "Customer", "Stripping"]
