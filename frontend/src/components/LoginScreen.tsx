import { useState, type FormEvent } from "react";
import { api, messageOf } from "../api";

/** LoginScreen — вход по логину и паролю, когда на сервере включена аутентификация. После успеха вызывает onSuccess. */
export function LoginScreen({ onSuccess }: { onSuccess: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  /** submit — отправляет логин на сервер; при ошибке показывает текст и очищает пароль. */
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api.login(username, password);
      onSuccess();
    } catch (reason) {
      setError(messageOf(reason, "Не удалось войти"));
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-screen">
      <form className="modal-card login-card" onSubmit={(event) => void submit(event)}>
        <h1 className="section-title login-title">AnemoBook</h1>
        <p className="modal-text">Вход в журнал провизии</p>
        <input
          className="form-input"
          name="username"
          autoComplete="username"
          autoCapitalize="none"
          placeholder="Логин"
          value={username}
          onChange={(event) => setUsername(event.target.value)}
          required
        />
        <input
          className="form-input"
          type="password"
          name="password"
          autoComplete="current-password"
          placeholder="Пароль"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          required
        />
        {error && <div className="detail-box error">{error}</div>}
        <button type="submit" className="btn-primary wide" disabled={busy || !username || !password}>
          {busy ? "Вхожу…" : "Войти"}
        </button>
      </form>
    </main>
  );
}
