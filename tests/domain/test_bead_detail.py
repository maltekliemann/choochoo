"""Tests for BeadDetail and Dependency domain models."""

from choochoo.domain.bead_detail import BeadDetail, Dependency


class TestDependency:
    def test_construction(self) -> None:
        dep = Dependency(bead_id="mol-1", dependency_type="blocks")
        assert dep.bead_id == "mol-1"
        assert dep.dependency_type == "blocks"

    def test_frozen(self) -> None:
        dep = Dependency(bead_id="mol-1", dependency_type="blocks")
        try:
            dep.bead_id = "mol-2"  # type: ignore[misc]
            assert False, "Expected FrozenInstanceError"
        except AttributeError:
            pass

    def test_equality(self) -> None:
        a = Dependency(bead_id="mol-1", dependency_type="blocks")
        b = Dependency(bead_id="mol-1", dependency_type="blocks")
        assert a == b

    def test_inequality(self) -> None:
        a = Dependency(bead_id="mol-1", dependency_type="blocks")
        b = Dependency(bead_id="mol-1", dependency_type="parent-child")
        assert a != b


class TestBeadDetail:
    def test_minimal_construction(self) -> None:
        bead = BeadDetail(bead_id="b-1", title="My bead", status="open")
        assert bead.bead_id == "b-1"
        assert bead.title == "My bead"
        assert bead.status == "open"
        assert bead.description == ""
        assert bead.acceptance_criteria == ""
        assert bead.assignee == ""
        assert bead.issue_type == ""
        assert bead.dependencies == []
        assert bead.dependents == []

    def test_full_construction(self) -> None:
        deps = [Dependency(bead_id="child-1", dependency_type="parent-child")]
        dependents = [Dependency(bead_id="blocker", dependency_type="blocks")]
        bead = BeadDetail(
            bead_id="mol-1",
            title="Root mol",
            status="open",
            description="desc",
            acceptance_criteria="pytest",
            assignee="ralph-choochoo",
            issue_type="molecule",
            dependencies=deps,
            dependents=dependents,
        )
        assert bead.bead_id == "mol-1"
        assert bead.description == "desc"
        assert bead.acceptance_criteria == "pytest"
        assert bead.assignee == "ralph-choochoo"
        assert bead.issue_type == "molecule"
        assert len(bead.dependencies) == 1
        assert bead.dependencies[0].dependency_type == "parent-child"
        assert len(bead.dependents) == 1
        assert bead.dependents[0].dependency_type == "blocks"

    def test_frozen(self) -> None:
        bead = BeadDetail(bead_id="b-1", title="t", status="open")
        try:
            bead.bead_id = "b-2"  # type: ignore[misc]
            assert False, "Expected FrozenInstanceError"
        except AttributeError:
            pass

    def test_equality(self) -> None:
        a = BeadDetail(bead_id="b-1", title="t", status="open")
        b = BeadDetail(bead_id="b-1", title="t", status="open")
        assert a == b
