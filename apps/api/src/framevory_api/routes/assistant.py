from uuid import UUID

from fastapi import APIRouter, status

from framevory.media.service import MediaService
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.routes.assets import asset_out
from framevory_api.routes.search import hit_out
from framevory_api.search_schemas import (
    AssistantOut,
    AssistantRequestBody,
    ConversationOut,
    ConversationTurnOut,
)

router = APIRouter(prefix="/orgs/{org_id}/assistant", tags=["assistant"])


@router.post("")
async def ask_assistant(
    body: AssistantRequestBody, access: Member, services: ServicesDep, db: Db
) -> AssistantOut:
    """Answer a question about the library with assets the member may see."""
    reply = await services.assistant.reply(db, access, body.conversation_id, body.message)
    assets = [*reply.assets, *(hit.asset for hit in reply.results)]
    versions = await MediaService.current_derivatives(db, access.tenant_id, assets)
    return AssistantOut(
        conversation_id=reply.conversation_id,
        answer=reply.answer,
        assets=[asset_out(asset, versions) for asset in reply.assets],
        results=[hit_out(hit, versions) for hit in reply.results],
    )


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: UUID, access: Member, services: ServicesDep, db: Db
) -> ConversationOut:
    """Return the questions and answers of an own conversation."""
    turns = await services.assistant.turns(db, access, conversation_id)
    assets = [asset for turn in turns for asset in turn.assets]
    versions = await MediaService.current_derivatives(db, access.tenant_id, assets)
    return ConversationOut(
        id=conversation_id,
        turns=[
            ConversationTurnOut(
                id=turn.id,
                role=turn.role,
                content=turn.content,
                assets=[asset_out(asset, versions) for asset in turn.assets],
                created_at=turn.created_at,
            )
            for turn in turns
        ],
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: UUID, access: Member, services: ServicesDep, db: Db
) -> None:
    """Delete an own conversation."""
    await services.assistant.delete(db, access, conversation_id)
