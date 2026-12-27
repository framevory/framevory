import { useMutation } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Field, Spinner, Textarea } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import type { Organization } from "../../lib/session";
import type { Asset } from "../library/assets";
import { AssetThumbnail } from "../library/AssetThumbnail";
import { answerParts } from "./search";

const MAX_MESSAGE_LENGTH = 2000;

interface Turn {
  id: number;
  role: "user" | "assistant";
  content: string;
  assets: Asset[];
}

/** Conversational search; answers cite only assets that the server checked. */
export function AssistantPanel({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
  const orgId = organization.id;
  const [conversationId, setConversationId] = useState<string>();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [message, setMessage] = useState("");
  const add = (turn: Omit<Turn, "id">) => {
    setTurns((current) => [...current, { ...turn, id: current.length }]);
  };
  const ask = useMutation({
    mutationFn: (text: string) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/assistant", {
          params: { path: { org_id: orgId } },
          body: { message: text, conversation_id: conversationId },
        }),
      ),
    onMutate: (text) => {
      add({ role: "user", content: text, assets: [] });
      setMessage("");
    },
    onSuccess: (reply) => {
      setConversationId(reply.conversation_id);
      add({ role: "assistant", content: reply.answer, assets: reply.assets });
    },
  });
  const clear = useMutation({
    mutationFn: async (id: string) => {
      await unwrap(
        api.DELETE("/api/v1/orgs/{org_id}/assistant/conversations/{conversation_id}", {
          params: { path: { org_id: orgId, conversation_id: id } },
        }),
      );
    },
    onSuccess: () => {
      setConversationId(undefined);
      setTurns([]);
      ask.reset();
    },
  });
  return (
    <aside
      aria-label={t("assistant.title")}
      className="border-line bg-soft max-xl:border-t xl:w-84 xl:shrink-0 xl:rounded-br-2xl xl:border-l"
    >
      <div className="flex flex-col gap-5 px-4 py-6 md:px-6 xl:sticky xl:top-17 xl:h-[calc(100vh-4.75rem)]">
        <div>
          <div className="flex min-h-9 items-center justify-between gap-2">
            <h2 className="text-section text-ink">{t("assistant.title")}</h2>
            {conversationId && (
              <Button
                variant="ghost"
                busy={clear.isPending}
                onClick={() => {
                  clear.mutate(conversationId);
                }}
              >
                {t("assistant.clear")}
              </Button>
            )}
          </div>
          <p className="text-sm text-muted">{t("assistant.intro")}</p>
        </div>
        <div className="flex-1 space-y-4 xl:overflow-y-auto">
          {turns.length > 0 && (
            <ol aria-live="polite" className="space-y-4">
              {turns.map((turn) => (
                <TurnView key={turn.id} turn={turn} organization={organization} />
              ))}
            </ol>
          )}
          {ask.isPending && <Spinner label={t("assistant.thinking")} />}
          {ask.isError && <Alert>{errorMessage(ask.error, t)}</Alert>}
          {clear.isError && <Alert>{errorMessage(clear.error, t)}</Alert>}
        </div>
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            const text = message.trim();
            if (text) ask.mutate(text);
          }}
        >
          <Field label={t("assistant.question")}>
            {(id) => (
              <Textarea
                id={id}
                rows={2}
                maxLength={MAX_MESSAGE_LENGTH}
                placeholder={t("assistant.placeholder")}
                value={message}
                onChange={(event) => {
                  setMessage(event.target.value);
                }}
              />
            )}
          </Field>
          <Button type="submit" busy={ask.isPending} disabled={!message.trim()}>
            {t("assistant.ask")}
          </Button>
          <p className="text-xs text-muted">{t("assistant.privacy")}</p>
        </form>
      </div>
    </aside>
  );
}

/** A question, or an answer with links to the assets it cites. */
function TurnView({ turn, organization }: { turn: Turn; organization: Organization }) {
  const { t } = useTranslation();
  const assets = new Map(turn.assets.map((asset) => [asset.id, asset]));
  const mine = turn.role === "user";
  return (
    <li className={`text-sm text-ink ${mine ? "ml-8 w-fit rounded-xl bg-hover px-3 py-2" : ""}`}>
      <p className="sr-only">{mine ? t("assistant.you") : t("assistant.answer")}</p>
      {mine ? (
        <p className="whitespace-pre-wrap">{turn.content}</p>
      ) : (
        <p className="whitespace-pre-wrap">
          {turn.content
            ? answerParts(turn.content).map((part, index) => {
                if ("text" in part) return <span key={index}>{part.text}</span>;
                const asset = assets.get(part.assetId);
                return asset ? (
                  <Link
                    key={index}
                    to="/app/$orgSlug/assets/$assetId"
                    params={{ orgSlug: organization.slug, assetId: asset.id }}
                    className="link"
                  >
                    {asset.name}
                  </Link>
                ) : null;
              })
            : t("assistant.noAnswer")}
        </p>
      )}
      {turn.assets.length > 0 && (
        <ul aria-label={t("assistant.cited")} className="mt-3 space-y-2">
          {turn.assets.map((asset) => (
            <li key={asset.id}>
              <Link
                to="/app/$orgSlug/assets/$assetId"
                params={{ orgSlug: organization.slug, assetId: asset.id }}
                className="flex items-center gap-2.5 rounded-lg hover:underline"
              >
                <span className="w-14 shrink-0">
                  <AssetThumbnail asset={asset} />
                </span>
                <span className="min-w-0 truncate">{asset.name}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}
