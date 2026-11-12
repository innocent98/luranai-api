from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.schemas.explore import (
    ConversationSource,
    PersonalBusinessesResponse,
    PersonalBusinessItem,
    PersonalBusinessRelationship,
    SourceMeta,
    TenantCategory,
)


class TestTenantCategory:
    def test_all_thirteen_values_are_defined(self):
        expected = {
            "retail_ecommerce",
            "software_saas",
            "food_beverage",
            "health_wellness",
            "beauty_personal_care",
            "education_coaching",
            "professional_services",
            "financial_insurance",
            "travel_hospitality",
            "real_estate",
            "media_arts_entertainment",
            "nonprofit",
            "other",
        }
        assert {c.value for c in TenantCategory} == expected

    def test_values_are_str_subclass(self):
        # Required so Pydantic + SQLAlchemy treat them as strings.
        assert isinstance(TenantCategory.RETAIL_ECOMMERCE, str)
        assert TenantCategory.RETAIL_ECOMMERCE == "retail_ecommerce"


class TestConversationSource:
    def test_all_eight_values_are_defined(self):
        expected = {
            "widget",
            "explore_personal",
            "explore_browse",
            "explore_search",
            "explore_channel_post",
            "direct",
            "whatsapp",
            "unknown",
        }
        assert {s.value for s in ConversationSource} == expected

    def test_values_are_str_subclass(self):
        # Required so Pydantic + DB column comparisons work as strings.
        assert isinstance(ConversationSource.WIDGET, str)
        assert ConversationSource.WIDGET == "widget"


class TestSourceMeta:
    def test_accepts_documented_keys(self):
        meta = SourceMeta(
            category_filter="retail_ecommerce",
            search_query_present=True,
            position=4,
            page=2,
        )
        assert meta.position == 4

    def test_unknown_keys_silently_dropped(self):
        # Pydantic v2 with extra="ignore" drops unknowns silently.
        meta = SourceMeta.model_validate({"position": 1, "totally_made_up": "x"})
        assert not hasattr(meta, "totally_made_up")

    def test_all_keys_optional(self):
        SourceMeta()  # must not raise

    def test_category_filter_validated_against_enum(self):
        with pytest.raises(ValidationError):
            SourceMeta(category_filter="not_a_real_category")


class TestPersonalBusinessModels:
    def test_relationship_minimal_construction(self):
        # Only required fields — defaults must let nullable fields be omitted.
        r = PersonalBusinessRelationship(
            is_followed=False,
            last_activity_at=datetime.now(UTC),
        )
        assert r.followed_at is None
        assert r.last_chat_at is None

    def test_relationship_requires_is_followed_and_last_activity(self):
        with pytest.raises(ValidationError):
            PersonalBusinessRelationship()  # missing both required fields

    def test_personal_business_item_minimal_construction(self):
        # Only the required fields populated; nullable fields default to None.
        item = PersonalBusinessItem(
            public_slug="test-co",
            display_name="Test Co",
            is_featured=False,
            created_at=datetime.now(UTC),
            relationship=PersonalBusinessRelationship(
                is_followed=True,
                last_activity_at=datetime.now(UTC),
            ),
        )
        assert item.description is None
        assert item.category is None
        assert item.relationship.is_followed is True

    def test_response_envelope_with_empty_list(self):
        resp = PersonalBusinessesResponse(businesses=[])
        assert resp.businesses == []

    def test_response_envelope_default_empty_list(self):
        # Should be possible to construct without explicitly passing businesses=[].
        resp = PersonalBusinessesResponse()
        assert resp.businesses == []


class TestSourceMetaAttribution:
    def test_explore_channel_post_is_a_conversation_source(self):
        from app.utils.attribution import coerce_source

        assert ConversationSource.EXPLORE_CHANNEL_POST.value == "explore_channel_post"
        assert coerce_source("explore_channel_post") == "explore_channel_post"
        assert len(ConversationSource.EXPLORE_CHANNEL_POST.value) <= 32

    def test_post_id_is_lower_cased(self):
        meta = SourceMeta(post_id="0F8FAD5B-D9CB-469F-A165-70867728950E")
        assert meta.post_id == "0f8fad5b-d9cb-469f-a165-70867728950e"

    @pytest.mark.parametrize("junk", ["not-a-uuid", "", 123, ["x"], {"a": 1}, None])
    def test_junk_post_id_becomes_none(self, junk):
        assert SourceMeta(post_id=junk).post_id is None

    def test_reason_accepts_every_known_code(self):
        from app.services.explore_ranking_weights import REASON_ORDER

        for code in REASON_ORDER:
            assert SourceMeta(reason=code).reason == code

    @pytest.mark.parametrize("junk", ["made_up", "", 5, None])
    def test_unknown_reason_becomes_none(self, junk):
        assert SourceMeta(reason=junk).reason is None

    @pytest.mark.parametrize("value", [True, False, None])
    def test_ranked_accepts_bool_or_null(self, value):
        assert SourceMeta(ranked=value).ranked is value

    def test_model_dump_is_json_serialisable(self):
        import json

        meta = SourceMeta(
            post_id="0F8FAD5B-D9CB-469F-A165-70867728950E",
            ranked=True,
            reason="new",
            category_filter="retail_ecommerce",
        )
        assert json.loads(json.dumps(meta.model_dump()))["post_id"] == (
            "0f8fad5b-d9cb-469f-a165-70867728950e"
        )
