import { useMutation } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, Field, Spinner, Textarea } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { useMediaQuery } from "../../lib/media";
import type { Organization } from "../../lib/session";
import type { Asset } from "../library/assets";
import { AssetThumbnail } from "../library/AssetThumbnail";
import { answerParts } from "./search";

const MAX_MESSAGE_LENGTH = 2000;
const WIDE_QUERY = "(min-width: 80rem)";

interface Turn {
  id: number;
  role: "user" | "assistant";
  content: string;
  assets: Asset[];
}

/** Conversational search; it keeps the conversation while it is closed or hidden. */
export function AssistantPanel({
  organization,
  open,
  visible,
  onClose,
}: {
  organization: Organization;
  open: boolean;
  visible: boolean;
  onClose: () => void;
}) {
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
  const wide = useMediaQuery(WIDE_QUERY);
  const input = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (open) input.current?.focus();
  }, [open]);
  const shown = open && visible;
  const history = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (history.current) history.current.scrollTop = history.current.scrollHeight;
  }, [shown, turns, ask.isPending]);
  if (!shown) return null;
  const clearButton = conversationId && (
    <Button
      variant="ghost"
      busy={clear.isPending}
      onClick={() => {
        clear.mutate(conversationId);
      }}
    >
      {t("assistant.clear")}
    </Button>
  );
  const content = (
    <>
      <p className="text-sm text-muted">{t("assistant.intro")}</p>
      <div ref={history} className="flex-1 space-y-4 overflow-y-auto">
        {turns.length > 0 && (
          <ol aria-live="polite" className="space-y-4">
            {turns.map((turn) => (
              <TurnView
                key={turn.id}
                turn={turn}
                organization={organization}
                onOpen={wide ? undefined : onClose}
              />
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
              ref={input}
              id={id}
              data-autofocus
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
        <div className="flex items-center justify-between gap-2">
          <Button type="submit" busy={ask.isPending} disabled={!message.trim()}>
            {t("assistant.ask")}
          </Button>
          {clearButton}
        </div>
        <p className="text-xs text-muted">{t("assistant.privacy")}</p>
      </form>
    </>
  );
  if (!wide) {
    return (
      <Dialog title={t("assistant.title")} size="sheet" onClose={onClose}>
        <div className="flex min-h-0 flex-1 flex-col gap-5">{content}</div>
      </Dialog>
    );
  }
  return (
    <aside
      aria-label={t("assistant.title")}
      className="w-84 shrink-0 rounded-br-2xl border-l border-line bg-soft"
    >
      <div className="sticky top-17 flex h-[calc(100vh-4.75rem)] flex-col gap-5 px-6 py-6">
        <div className="-mb-3 flex min-h-9 items-center justify-between gap-2">
          <h2 className="text-section text-ink">{t("assistant.title")}</h2>
          <button
            type="button"
            aria-label={t("common.close")}
            className="-mr-1.5 rounded-lg p-1.5 text-muted hover:bg-hover hover:text-ink"
            onClick={onClose}
          >
            <X aria-hidden className="size-5" />
          </button>
        </div>
        {content}
      </div>
    </aside>
  );
}

/** A question, or an answer with links to the assets it cites. */
function TurnView({
  turn,
  organization,
  onOpen,
}: {
  turn: Turn;
  organization: Organization;
  onOpen?: () => void;
}) {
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
                    onClick={onOpen}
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
                onClick={onOpen}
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
