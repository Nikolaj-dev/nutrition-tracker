import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Shared } from "../App";
import { api, messageOf } from "../api";
import { dayMonth, formatTime, iconFor, ru, todayKey } from "../format";
import type { ChatItem, ChatMessage } from "../types";
import { Icon } from "./Icons";

const MAX_SIDE = 1280;
const JPEG_QUALITY = 0.82;

type Photo = { preview: string; data: string };
type Pending = { text: string; photo: Photo | null };

type SpeechResult = { results: ArrayLike<ArrayLike<{ transcript: string }>> };
type Recognizer = { lang: string; interimResults: boolean; start: () => void; onresult: ((event: SpeechResult) => void) | null; onend: (() => void) | null };
type RecognizerClass = new () => Recognizer;

function speechClass(): RecognizerClass | null {
  const scope = window as unknown as { SpeechRecognition?: RecognizerClass; webkitSpeechRecognition?: RecognizerClass };
  return scope.SpeechRecognition ?? scope.webkitSpeechRecognition ?? null;
}

async function compressPhoto(file: File): Promise<Photo> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext("2d")?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const url = canvas.toDataURL("image/jpeg", JPEG_QUALITY);
  return { preview: url, data: url.slice(url.indexOf(",") + 1) };
}

const SOURCE_LABEL: Record<NonNullable<ChatItem["source"]>, string> = {
  preset: "из пресета",
  adjusted: "сверено с БЖУ",
  estimate: "",
};

type Props = Shared & { onClose: () => void };

export function ChatTab({ date, setDate, goTo, toast, onClose }: Props) {
  const [messages, setMessages] = useState<ChatMessage[] | null>(null);
  const [configured, setConfigured] = useState(true);
  const [text, setText] = useState("");
  const [photo, setPhoto] = useState<Photo | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState("");
  const [listening, setListening] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const Speech = speechClass();

  useEffect(() => {
    // The system back gesture should close the full-screen chat, not leave the app.
    if (!window.history.state?.chat) window.history.pushState({ chat: true }, "");
    const onPop = () => onClose();
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  useEffect(() => {
    const field = input.current;
    if (!field) return;
    field.style.height = "auto";
    field.style.height = `${Math.min(field.scrollHeight, 132)}px`;
  }, [text]);

  useEffect(() => {
    api.chatHistory().then(
      (result) => {
        setMessages(result.messages);
        setConfigured(result.configured);
      },
      (reason) => setError(messageOf(reason, "Не удалось загрузить чат")),
    );
  }, []);

  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight, behavior: "smooth" });
  }, [messages, pending, error]);

  function openJournal(day: string) {
    window.history.replaceState(null, "");
    setDate(day);
    goTo("journal");
  }

  async function send(event?: FormEvent) {
    event?.preventDefault();
    const clean = text.trim();
    if ((!clean && !photo) || pending) return;
    const draft = { text: clean, photo };
    setPending(draft);
    setText("");
    setPhoto(null);
    setError("");
    try {
      const result = await api.chatSend({ text: clean, date, image: draft.photo ? { mime_type: "image/jpeg", data: draft.photo.data } : null });
      setMessages((current) => [...(current ?? []), ...result.messages]);
    } catch (reason) {
      setError(messageOf(reason, "Gemini не ответил"));
      setText(draft.text);
      setPhoto(draft.photo);
    } finally {
      setPending(null);
    }
  }

  async function pickPhoto(files: FileList | null) {
    const file = files?.[0];
    if (!file) return;
    try {
      setPhoto(await compressPhoto(file));
    } catch {
      toast("Не удалось прочитать фото");
    }
  }

  function listen() {
    if (!Speech || listening) return;
    const recognizer = new Speech();
    recognizer.lang = "ru-RU";
    recognizer.interimResults = false;
    recognizer.onresult = (event) => setText((current) => `${current ? `${current} ` : ""}${event.results[0][0].transcript}`);
    recognizer.onend = () => setListening(false);
    setListening(true);
    recognizer.start();
  }

  async function clear() {
    if (!window.confirm("Очистить историю чата? Записи в журнале останутся.")) return;
    try {
      await api.chatClear();
      setMessages([]);
    } catch (reason) {
      toast(messageOf(reason, "Не удалось очистить чат"));
    }
  }

  const isToday = date === todayKey();
  const status = !configured ? "Gemini не настроен на сервере" : pending ? "печатает…" : "в сети";
  const canSend = (text.trim() !== "" || photo !== null) && !pending;

  return (
    <section className="chat-pane">
      <div className="tg-header">
        <button type="button" className="icon-btn tg-back" aria-label="Назад" onClick={() => (window.history.state?.chat ? window.history.back() : onClose())}>
          <Icon name="chevron" size={22} />
        </button>
        <div className="tg-avatar">🧪</div>
        <div className="tg-title">
          <div className="tg-name">Ассистент питания</div>
          <div className={`tg-status${pending ? " typing" : ""}`}>{status}</div>
        </div>
        <button type="button" className="tg-day" onClick={() => openJournal(date)} title="Записи пойдут в этот день">
          → {isToday ? "сегодня" : dayMonth(date)}
        </button>
        {messages && messages.length > 0 && (
          <button type="button" className="icon-btn" aria-label="Очистить чат" onClick={() => void clear()}>
            <Icon name="trash" size={17} />
          </button>
        )}
      </div>

      <div className="tg-messages" ref={list}>
        {messages === null && !error && <div className="tg-hint">Загрузка…</div>}
        {messages?.length === 0 && !pending && (
          <div className="tg-hint">
            Напишите, что съели или выпили, или пришлите фото — Gemini посчитает КБЖУ и сразу запишет в журнал.
            <br />
            Например: «кофе 300 мл с молоком и 2 ложками сахара».
          </div>
        )}
        {(messages ?? []).map((message) => (
          <div key={message.id} className={`msg-row ${message.role}`}>
            <div className="msg-bubble">
              {message.has_photo && <div className="msg-photo-tag">📷 Фото</div>}
              {message.text && <div>{message.text}</div>}
              {message.items.length > 0 && (
                <div className="msg-items">
                  {message.items.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className="msg-item-line"
                      onClick={() => openJournal(message.date)}
                    >
                      <span>{iconFor(item.item_name, item.entry_type)}</span>
                      <span className="msg-item-name">
                        {item.item_name}
                        {item.amount_text ? ` · ${item.amount_text}` : ""}
                        {item.source && SOURCE_LABEL[item.source] && <small className={`msg-src ${item.source}`}>{SOURCE_LABEL[item.source]}</small>}
                      </span>
                      <span className="msg-item-hp">
                        {ru(item.calories)} <small>±{ru(item.calories_dev)}</small>
                      </span>
                    </button>
                  ))}
                  <div className="msg-items-total">
                    Итого {ru(message.items.reduce((sum, item) => sum + item.calories, 0))} HP · {dayMonth(message.date)}
                  </div>
                </div>
              )}
            </div>
            <div className="msg-meta">
              {formatTime(message.created_at)} {message.role === "user" ? "✓✓" : ""}
            </div>
          </div>
        ))}
        {pending && (
          <>
            <div className="msg-row user">
              <div className="msg-bubble">
                {pending.photo && <img className="msg-photo" src={pending.photo.preview} alt="" />}
                {pending.text && <div>{pending.text}</div>}
              </div>
              <div className="msg-meta">отправка…</div>
            </div>
            <div className="msg-row bot">
              <div className="msg-bubble typing-dots" aria-label="Gemini печатает">
                <i />
                <i />
                <i />
              </div>
            </div>
          </>
        )}
        {error && <div className="tg-error">{error}</div>}
      </div>

      {photo && (
        <div className="tg-attachment">
          <img src={photo.preview} alt="Фото для отправки" />
          <span>Фото будет отправлено вместе с сообщением</span>
          <button type="button" className="icon-btn" aria-label="Убрать фото" onClick={() => setPhoto(null)}>
            <Icon name="close" size={16} />
          </button>
        </div>
      )}
      <form className="tg-input-bar" onSubmit={(event) => void send(event)}>
        <label className="tg-icon-btn" title="Фото блюда">
          <Icon name="clip" size={20} />
          <input
            type="file"
            accept="image/*"
            style={{ display: "none" }}
            onChange={(event) => {
              void pickPhoto(event.target.files);
              event.target.value = "";
            }}
          />
        </label>
        <textarea
          ref={input}
          className="tg-input"
          rows={1}
          placeholder={listening ? "Говорите…" : "Что съели или выпили?"}
          value={text}
          maxLength={2000}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              void send();
            }
          }}
        />
        {canSend || !Speech ? (
          <button type="submit" className="tg-send-btn" aria-label="Отправить" disabled={!canSend}>
            <Icon name="send" size={18} />
          </button>
        ) : (
          <button type="button" className={`tg-send-btn${listening ? " listening" : ""}`} aria-label="Голосовой ввод" onClick={listen}>
            <Icon name="mic" size={18} />
          </button>
        )}
      </form>
    </section>
  );
}
