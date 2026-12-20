"""Request bodies for site payments and checkout.

Only types and hard size caps live here; business rules (key shape, quantities, prices) are checked
in the service so every violation comes back in the module's own error body.
"""

from pydantic import BaseModel, ConfigDict


class PaymentKeysPut(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=400)

    public_key: str
    secret_key: str
