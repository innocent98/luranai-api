"""Tuning constants for the Explore ranking (B1/B2).

Every term is a plain number so the ranking can be retuned in one place.
`interaction` (tenant-level, including the downvote penalty) and `seen_penalty`
are B3 and deliberately absent here (R11): no dead constants.
"""

# --- Relationship (follow + recent chat share one cap) ---
# A followed business is the strongest signal the customer gives us.
FOLLOWING = 30
# The customer chatted with the business recently.
CHATTED_RECENTLY = 15
# following + chatted_recently never exceed this together, so one business
# cannot dominate on relationship alone.
RELATIONSHIP_CAP = 40
CHATTED_WINDOW_DAYS = 30

# --- Past experience (mean of the customer's own session ratings) ---
GOOD_EXPERIENCE = 10
BAD_EXPERIENCE = -15
# Mean >= GOOD_MIN_MEAN is good; mean <= BAD_MAX_MEAN is bad; in between is 0.
GOOD_MIN_MEAN = 4.0
BAD_MAX_MEAN = 2.0
EXPERIENCE_WINDOW_DAYS = 180

# --- Category affinity (share of the customer's affinity set in this category) ---
CATEGORY_AFFINITY_MAX = 20
AFFINITY_CHAT_WINDOW_DAYS = 180
AFFINITY_REACTION_WINDOW_DAYS = 90

# --- Location (R14) ---
LOCATION_CITY = 20  # local, same city
LOCATION_REGION = 14  # local, same region (city differs or is unknown)
LOCATION_NATIONWIDE = 8  # nationwide seller in the customer's country
LOCATION_WORLDWIDE = 4  # worldwide seller, any customer with a place
LOCATION_ELSEWHERE = -8  # local seller in another region or country

# --- Popularity (distinct authenticated customers in the window, log-scaled) ---
POPULARITY_MAX = 10
POPULARITY_WINDOW_DAYS = 7
# This many distinct people reach the cap.
POPULARITY_SATURATION = 50

# --- Fresh and featured ---
FRESH_TENANT = 5
FRESH_TENANT_DAYS = 30
FEATURED = 6

# --- Jitter: stable per (customer, tenant, day), breaks ties without churn ---
JITTER_AMPLITUDE = 3.0

# --- Posts column ---
# Share of the business fit that carries into a post's score.
POST_FIT_FACTOR = 0.6
POST_RECENCY_MAX = 40
POST_RECENCY_HALF_LIFE_DAYS = 3
POST_MAX_AGE_DAYS = 30
POST_PIN_BOOST = 8
# A pin only helps while the post is younger than this.
POST_PIN_DAYS = 7
POST_QUALITY_MAX = 10
# Smoothing: the audience is never treated as smaller than this (R12).
POST_QUALITY_AUDIENCE_FLOOR = 25
# Positive-reaction rate that earns the full quality score.
POST_QUALITY_SATURATION_RATE = 0.20
# At most this many posts per tenant in one returned list (R15).
MAX_POSTS_PER_TENANT = 2

# --- Holdout (R22): this percent of customers get the unranked default order ---
HOLDOUT_PERCENT = 10
VARIANT_RANKED = "v1"
VARIANT_HOLDOUT = "default"

# --- Reasons shown to the customer ---
MAX_REASONS = 3
REASON_AREA_MIN_POINTS = 14  # a nationwide +8 never says "in your area"
REASON_POPULAR_MIN_POINTS = 5
REASON_CATEGORY_MIN_POINTS = 10
# Tie-break order when contributions are equal.
REASON_ORDER = (
    "following",
    "chatted_recently",
    "good_experience",
    "in_your_area",
    "popular_now",
    "new",
    "featured",
    "category_match",
)
