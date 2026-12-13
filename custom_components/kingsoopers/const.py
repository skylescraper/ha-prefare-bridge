"""Constants for King Soopers Groceries."""

DOMAIN = "kingsoopers"

API_BASE = "https://api.kroger.com/v1"
OAUTH2_AUTHORIZE = f"{API_BASE}/connect/oauth2/authorize"
OAUTH2_TOKEN = f"{API_BASE}/connect/oauth2/token"
SCOPES = "product.compact cart.basic:write profile.compact"

CONF_LOCATION_ID = "location_id"
CONF_LOCATION_NAME = "location_name"
CONF_TODO_ENTITY = "todo_entity"
CONF_BUDGET = "budget"
CONF_ZIP = "zip_code"

DEFAULT_BUDGET = 200.0
DEFAULT_ZIP = "80239"

STORAGE_VERSION = 1
SIGNAL_UPDATE = f"{DOMAIN}_update"

EVENT_DRAFT_BUILT = f"{DOMAIN}_draft_built"
EVENT_CART_PUSHED = f"{DOMAIN}_cart_pushed"
EVENT_ORDER_RECORDED = f"{DOMAIN}_order_recorded"

# Kyle's rule: never add or suggest alcohol.
ALCOHOL_CATEGORY_WORDS = (
    "adult beverage",
    "beer",
    "wine",
    "spirits",
    "liquor",
    "alcohol",
)
ALCOHOL_DESCRIPTION_WORDS = (
    "beer",
    "lager",
    " ipa",
    "stout",
    "vodka",
    "whiskey",
    "whisky",
    "tequila",
    "bourbon",
    "mezcal",
    "hard seltzer",
    "hard cider",
    "chardonnay",
    "cabernet",
    "pinot",
    "merlot",
    "sauvignon",
    "prosecco",
    "champagne",
    "sangria",
)
NOT_ALCOHOL_HINTS = ("vinegar", "root beer", "ginger beer", "non-alcoholic", "cooking wine")

# Status values for draft items
ST_OK = "ok"  # known item (remembered or confirmed), will be added
ST_GUESS = "guess"  # best guess, flagged for review
ST_QUESTION = "question"  # substitution question (usual item out / other on sale)
ST_NOT_FOUND = "not_found"  # nothing usable found
ST_SKIP = "skip"  # remembered as "not from King Soopers"
ST_BLOCKED = "blocked"  # alcohol
ST_REMOVED = "removed"  # gone from the list (deleted or checked off) before the cart was filled

ADDABLE = (ST_OK, ST_GUESS, ST_QUESTION)
