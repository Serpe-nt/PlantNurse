"""Numbers of the services package. One line of reason each; starting values unless stated."""

from __future__ import annotations

from datetime import time, timedelta
from types import MappingProxyType

from plantnurse.domain.enums import LazyFact, PhotoSize

# -- users ----------------------------------------------------------------------------------------
INVITE_CODE_BYTES = 24  # 192 random bits; base64url gives 32 characters (services.md Users)

# -- time -----------------------------------------------------------------------------------------
FUTURE_SLACK = timedelta(minutes=5)  # a time this far ahead of now is refused (services.md rule 4)

# -- inventory ------------------------------------------------------------------------------------
LAZY_FACT_ORDER = (  # the order intake asks in (services.md Inventory rule 8)
    LazyFact.spot,
    LazyFact.height,
    LazyFact.pot,
    LazyFact.medium,
    LazyFact.last_watering,
    LazyFact.new_to_home,
)
PLANT_NUMBER_PREFIX = "Plant "  # default nickname "Plant <n>"
SPECIES_CONFIDENCE_RANGE = (0.0, 1.0)  # a confidence is a share

# -- photos ---------------------------------------------------------------------------------------
PHOTO_CLEANUP_AT = time(4, 30)  # local time of the services.photo_cleanup job (app.md section 3)
JPEG_QUALITY = 90  # fixed so a regenerated copy is byte-identical to the first one
JPEG_SUBSAMPLING = "4:2:0"  # fixed for the same reason
PNG_COMPRESS_LEVEL = 6  # fixed for the same reason
THUMBNAIL_EDGE_PX = 320  # long edge of the thumbnail (starting value)
DERIVED_EDGE_PX = MappingProxyType(  # long edge of each derived copy; never upscaled
    {
        PhotoSize.px2576: 2576,
        PhotoSize.px1568: 1568,
        PhotoSize.thumbnail: THUMBNAIL_EDGE_PX,
    }
)
PHOTO_DERIVED_DIR = "derived"  # photos/derived/ holds regenerable copies; backups skip it
MAX_IMAGE_PIXELS = 64_000_000  # refuses bigger before decoding; fits 48-64 MP photos
PHOTO_FILE_MODE = 0o600  # photos are private to the process owner
