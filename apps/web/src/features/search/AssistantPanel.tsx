import { useMutation } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, Field, Spinner } from "../../components/ui";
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
    <aside aria-label={t("assistant.title")} className="xl:sticky xl:top-6 xl:self-start">
      <Card
        title={t("assistant.title")}
        actions={
          conversationId && (
            <Button
              variant="ghost"
              busy={clear.isPending}
              onClick={() => {
                clear.mutate(conversationId);
              }}
            >
              {t("assistant.clear")}
            </Button>
          )
        }
      >
        <div className="space-y-4">
          <p className="text-xs text-neutral-500">{t("assistant.privacy")}</p>
          {turns.length > 0 && (
            <ol aria-live="polite" className="space-y-3">
              {turns.map((turn) => (
                <TurnView key={turn.id} turn={turn} organization={organization} />
              ))}
            </ol>
          )}
          {ask.isPending && <Spinner label={t("assistant.thinking")} />}
          {ask.isError && <Alert>{errorMessage(ask.error, t)}</Alert>}
          {clear.isError && <Alert>{errorMessage(clear.error, t)}</Alert>}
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
                <textarea
                  id={id}
                  rows={3}
                  maxLength={MAX_MESSAGE_LENGTH}
                  placeholder={t("assistant.placeholder")}
                  value={message}
                  onChange={(event) => {
                    setMessage(event.target.value);
                  }}
                  className="block w-full rounded-md border-0 bg-white px-3 py-2 text-sm shadow-sm ring-1 ring-inset ring-neutral-300 placeholder:text-neutral-400 focus:ring-2 focus:ring-inset focus:ring-indigo-600 dark:bg-neutral-900 dark:ring-neutral-600"
                />
              )}
            </Field>
            <Button type="submit" busy={ask.isPending} disabled={!message.trim()}>
              {t("assistant.ask")}
            </Button>
          </form>
        </div>
      </Card>
    </aside>
  );
}

/** A question, or an answer with links to the assets it cites. */
function TurnView({ turn, organization }: { turn: Turn; organization: Organization }) {
  const { t } = useTranslation();
  const assets = new Map(turn.assets.map((asset) => [asset.id, asset]));
  const mine = turn.role === "user";
  return (
    <li
      className={`rounded-md p-3 text-sm ${mine ? "bg-neutral-100 dark:bg-neutral-800" : "ring-1 ring-neutral-200 dark:ring-neutral-700"}`}
    >
      <p className="mb-1 text-xs font-medium text-neutral-500">
        {mine ? t("assistant.you") : t("assistant.answer")}
      </p>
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
                    className="font-medium text-indigo-600 underline dark:text-indigo-400"
                  >
                    {asset.name}
                  </Link>
                ) : null;
              })
            : t("assistant.noAnswer")}
        </p>
      )}
      {turn.assets.length > 0 && (
        <ul aria-label={t("assistant.cited")} className="mt-3 grid grid-cols-3 gap-2">
          {turn.assets.map((asset) => (
            <li key={asset.id}>
              <Link
                to="/app/$orgSlug/assets/$assetId"
                params={{ orgSlug: organization.slug, assetId: asset.id }}
                aria-label={asset.name}
                className="block rounded-md focus-visible:outline-2 focus-visible:outline-indigo-600"
              >
                <AssetThumbnail asset={asset} />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}
