import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { isDemoAdmin, readAuthIntent, saveLogin, type DemoProfile } from "../account/demoProfiles";
import { useDemoAccount } from "../account/useDemoAccount";
import { requestBookingApi } from "../api/preorders";

type Challenge = { challenge_id: string; demo_code?: string };

export default function AccountPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const { setProfile } = useDemoAccount();
  const intent = readAuthIntent(location.state);
  const [challenge, setChallenge] = useState<Challenge>();
  const [phone, setPhone] = useState("");
  const [name, setName] = useState("");
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const fields = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      if (!challenge) {
        setChallenge(await requestBookingApi<Challenge>("/auth/code", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ phone }),
        }));
      } else {
        const result = await requestBookingApi<{ token: string; profile: DemoProfile }>("/auth/verify", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            challenge_id: challenge.challenge_id, code: fields.get("code"),
            name: name.trim() || "Пассажир", consent,
          }),
        });
        saveLogin(result.token, result.profile);
        setProfile(result.profile);
        navigate(isDemoAdmin(result.profile) && intent.from === "/my-trips" ? "/dispatcher" : intent.from, {
          replace: true, state: { resumeBooking: intent.resumeBooking },
        });
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось войти в аккаунт.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="account-page">
      <section className="account-card" aria-labelledby="account-heading">
        <span className="eyebrow">Личный кабинет</span>
        <h1 id="account-heading">Войти или зарегистрироваться</h1>
        <p className="account-note">
          Заказы и билеты сохраняются на сервере. Войдите с тем же номером на другом устройстве, чтобы открыть их.
        </p>
        <form className="account-form" onSubmit={handleSubmit}>
          {!challenge ? <>
            <label className="account-field">
              Номер телефона
              <input type="tel" value={phone} onChange={(event) => setPhone(event.target.value)}
                placeholder="+7 000 000-00-03" maxLength={24} required autoComplete="tel" />
            </label>
            <label className="account-field">
              Имя для нового аккаунта
              <input value={name} onChange={(event) => setName(event.target.value)} maxLength={60} autoComplete="given-name" />
            </label>
            <label className="demo-payment-option">
              <input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} required />
              <span>Согласен на обработку данных для оформления поездок. <Link to="/help/privacy">Какие данные сохраняются</Link></span>
            </label>
            <p className="account-note">
              В прототипе SMS заменено тестовым кодом. Используйте вымышленный номер +7 000 XXX-XX-XX.
              Аккаунт диспетчера — +70000000002.
            </p>
          </> : <>
            <p>Вход для номера {phone}. Код действует 5 минут.</p>
            {challenge.demo_code && <p className="account-note">Тестовый код — <strong>{challenge.demo_code}</strong>. SMS не отправляется.</p>}
            <label className="account-field">
              Код подтверждения
              <input name="code" inputMode="numeric" autoComplete="one-time-code" minLength={4} maxLength={8} required />
            </label>
          </>}
          {error && <p className="account-error" role="alert">{error}</p>}
          <button type="submit" className="btn btn--primary" disabled={busy}>
            {busy ? "Подождите…" : challenge ? "Войти" : "Получить код"}
          </button>
        </form>
        {challenge && <button type="button" className="btn btn--secondary account-demo-entry"
          onClick={() => { setChallenge(undefined); setError(""); }}>Изменить номер</button>}
      </section>
    </main>
  );
}
