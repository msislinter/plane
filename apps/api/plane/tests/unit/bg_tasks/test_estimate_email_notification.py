# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Estimate changes must reach notification emails with their values.

The update email had no estimate section, so an estimate change rendered an
empty "Updates" box, and removing an estimate raised inside the activity
tracker so no activity (and no email) was produced at all.
"""

import json

import pytest
from django.template.loader import render_to_string
from django.utils import timezone

from plane.bgtasks.email_notification_task import create_payload
from plane.bgtasks.issue_activities_task import issue_activity
from plane.db.models import Estimate, EstimatePoint, Issue, IssueActivity, Project

pytestmark = pytest.mark.unit


@pytest.fixture
def estimate_issue(db, workspace, create_user):
    project = Project.objects.create(name="Est", identifier="EST", workspace=workspace, created_by=create_user)
    issue = Issue.objects.create(name="Estimated issue", project=project, workspace=workspace)
    estimate = Estimate.objects.create(name="Points", type="points", project=project, workspace=workspace)
    points = {
        value: EstimatePoint.objects.create(estimate=estimate, value=value, project=project, workspace=workspace)
        for value in ("1", "3")
    }
    return {"user": create_user, "project": project, "issue": issue, "points": points}


def _update_estimate(ctx, old_point, new_point):
    issue_activity(
        type="issue.activity.updated",
        requested_data=json.dumps({"estimate_point": str(new_point.id) if new_point else None}),
        current_instance=json.dumps({"estimate_point": str(old_point.id) if old_point else None}),
        issue_id=str(ctx["issue"].id),
        actor_id=str(ctx["user"].id),
        project_id=str(ctx["project"].id),
        epoch=int(timezone.now().timestamp()),
    )


def test_estimate_update_records_activity(estimate_issue):
    points = estimate_issue["points"]
    _update_estimate(estimate_issue, points["1"], points["3"])

    activity = IssueActivity.objects.get(issue=estimate_issue["issue"], field="estimate_points")
    assert (activity.verb, activity.old_value, activity.new_value) == ("updated", "1", "3")


def test_estimate_removal_records_activity(estimate_issue):
    _update_estimate(estimate_issue, estimate_issue["points"]["3"], None)

    activity = IssueActivity.objects.get(issue=estimate_issue["issue"], field="estimate_points")
    assert (activity.verb, activity.old_value, activity.new_value) == ("removed", "3", None)


def _render(field, old_value, new_value):
    # Mirrors the payload notification_task stores, where values are str()-ed
    notification_data = {
        "actor": [
            {
                "issue_activity": {
                    "field": field,
                    "old_value": str(old_value),
                    "new_value": str(new_value),
                    "activity_time": "2026-01-01T10:00:00Z",
                }
            }
        ]
    }
    changes = create_payload(notification_data)["actor"]
    changes.pop("activity_time")
    return render_to_string(
        "emails/notifications/issue-updates.html",
        {
            "data": [
                {
                    "actor_detail": {"avatar_url": "", "first_name": "Ann", "last_name": "Lee"},
                    "changes": changes,
                    "issue_details": {"name": "Issue", "identifier": "EST-1"},
                    "activity_time": "10:00 AM",
                }
            ],
            "comments": [],
            "actors_involved": 1,
            "issue": {"issue_identifier": "EST-1", "name": "Issue"},
            "entity_type": "issue",
        },
    )


def _estimate_row(html):
    assert "Estimate:" in html
    return html.split("Estimate:", 1)[1].split("</table>", 1)[0]


@pytest.mark.parametrize("field", ["estimate_points", "estimate_categories"])
def test_email_shows_estimate_change(field):
    row = _estimate_row(_render(field, "1", "3"))
    assert "> 1 </p>" in row and "> 3 </p>" in row
    assert "None" not in row


def test_email_shows_newly_set_estimate():
    row = _estimate_row(_render("estimate_points", None, "5"))
    assert "> 5 </p>" in row
    assert "None" not in row and "forward-arrow" not in row


def test_email_shows_removed_estimate_struck_through():
    row = _estimate_row(_render("estimate_points", "3", None))
    assert "line-through" in row and "> 3 </p>" in row
    assert "None" not in row
