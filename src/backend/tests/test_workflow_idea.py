"""Idea status transitions (#86)."""

from heardloop.domain.workflow import PostStatus, can_transition


def test_idea_promotes_to_draft_only() -> None:
    assert can_transition(PostStatus.IDEA, PostStatus.DRAFT, require_approval=True)
    assert can_transition(PostStatus.IDEA, PostStatus.DRAFT, require_approval=False)
    assert not can_transition(PostStatus.IDEA, PostStatus.SCHEDULED, require_approval=False)
    assert not can_transition(PostStatus.IDEA, PostStatus.PUBLISHING, require_approval=False)
    assert not can_transition(PostStatus.IDEA, PostStatus.PUBLISHED, require_approval=False)
