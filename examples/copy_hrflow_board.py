import argparse

from pydantic import BaseModel

from hrtech_etl.connectors.hrflow import WarehouseHrflowConnector
from hrtech_etl.core.auth import ApiKeyAuth
from hrtech_etl.core.pipeline import pull
from hrtech_etl.core.types import Condition, Cursor, CursorMode, Operator, Resource


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Copy jobs from one HrFlow board to another using hrtech-etl."
    )

    parser.add_argument(
        "--api-key",
        required=True,
        help="HrFlow API key",
    )
    parser.add_argument(
        "--user-email",
        required=True,
        help="HrFlow user email",
    )
    parser.add_argument(
        "--origin-provider-key",
        required=True,
        help="Origin HrFlow board key (source of jobs).",
    )
    parser.add_argument(
        "--target-provider-key",
        required=True,
        help="Target HrFlow board key (destination of jobs).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="Number of jobs read per page (default: 10). Every page is copied.",
    )
    parser.add_argument(
        "--resource",
        choices=["job", "profile"],
        default="job",
        help="Resource type to transfer (job or profile).",
    )

    return parser.parse_args()


def main() -> None:
    args = parse_args()

    auth = ApiKeyAuth(
        base_url="https://api.hrflow.ai/v1",
        header_name="X-API-Key",
        api_key=args.api_key,
        extra_headers={"X-User-Email": args.user_email},
    )
    origin = WarehouseHrflowConnector(auth=auth)
    target = WarehouseHrflowConnector(auth=auth)

    where = [
        Condition(field="board_key", op=Operator.IN, value=[args.origin_provider_key])
    ]

    def move_to_target_board(job: BaseModel) -> BaseModel:
        return job.model_copy(update={"board_key": args.target_provider_key})

    # start from scratch (no cursor yet)
    cursor = Cursor(mode=CursorMode.UPDATED_AT, start=None, sort_by="asc")

    # --- PULL JOBS: HrFlow.ai -> HrFlow.ai ---
    cursor_jobs = pull(
        resource=Resource.JOB,
        origin=origin,
        target=target,
        cursor=cursor,
        where=where,
        formatter=move_to_target_board,
        batch_size=args.batch_size,
    )

    print("jobs cursor_start:", cursor_jobs.start)
    print("jobs cursor_end:", cursor_jobs.end)

    # # --- PULL PROFILES: HrFlow.ai -> HrFlow.ai ---
    # cursor_profiles = pull(
    #     resource=Resource.PROFILE,
    #     origin=origin,
    #     target=target,
    #     cursor=cursor,
    #     batch_size=5000,
    # )
    # print("profiles cursor_start:", cursor_profiles.start)
    # print("profiles cursor_end:", cursor_profiles.end)


if __name__ == "__main__":
    main()
