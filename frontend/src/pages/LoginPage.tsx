import { useState, type FormEvent } from "react";
import { Link, Navigate } from "react-router";

import { useAuth, type MfaChallenge } from "../auth/AuthContext";
import { ErrorMessage } from "../components/common";
import "./login-premium.css";

const benefits = [
  { title: "Gestion de flotte", detail: "Suivi, disponibilité et performance", path: "M3 5h12v10H3z M15 9h4l3 4v2h-7 M7 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4 M18 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4" },
  { title: "Opérations minières", detail: "Planification, exécution et contrôle", path: "M3 19h18 M5 16v-3a7 7 0 0 1 14 0v3 M12 6v7 M3 16h18" },
  { title: "Performance & productivité", detail: "Indicateurs opérationnels", path: "M4 20h17 M6 16v-4 M12 16V8 M18 16V4" },
  { title: "Géolocalisation & traçabilité", detail: "Suivi des engins et des flux", path: "M12 22S4 14 4 9a8 8 0 0 1 16 0c0 5-8 13-8 13z M12 6a3 3 0 1 0 0 6 3 3 0 0 0 0-6" },
  { title: "Exploitation digitale", detail: "Données, alertes et décisions", path: "M3 18l6-6 5 3 7-10 M16 5h5v5" },
];


export function LoginPage() {
  const { status, login, verifyMfa } = useAuth();
  const [workspace, setWorkspace] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [challenge, setChallenge] = useState<MfaChallenge | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [submitting, setSubmitting] = useState(false);

  if (status === "authenticated") return <Navigate to="/" replace />;

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      if (challenge) {
        await verifyMfa(challenge, code);
      } else {
        const next = await login(workspace, email, password);
        setPassword("");
        setChallenge(next);
      }
    } catch (err) {
      setError(err);
      setPassword("");
      setCode("");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="login-premium">
      <section className="login-premium-intro" aria-label="Présentation de MineFleet360">
        <p className="login-premium-eyebrow">CONNECTED MINING &amp; FLEET INTELLIGENCE</p>
        <h2>Plateforme de gestion intelligente des flottes <span>et opérations minières</span></h2>
        <ul className="login-premium-benefits">
          {benefits.map((benefit) => (
            <li key={benefit.title}>
              <span className="login-premium-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={benefit.path} /></svg></span>
              <div><strong>{benefit.title}</strong><small>{benefit.detail}</small></div>
            </li>
          ))}
        </ul>
      </section>
      <form className="login-premium-card" onSubmit={(e) => void submit(e)} aria-labelledby="login-title" aria-busy={submitting}>
        <header className="login-premium-brand">
          <svg className="login-premium-logo" viewBox="0 0 120 64" aria-hidden="true"><path d="M12 39 48 9 63 22 75 13 109 40 77 25 64 34 48 22Z" fill="#eaf7ff"/><path d="M104 27C144 51 24 79 9 48 4 37 26 29 38 27 5 45 38 57 73 48 99 41 110 34 104 27Z" fill="#19d5eb"/><path d="M46 35h24l-4 10H43zM70 37h10l4 8H67z" fill="#fff"/><circle cx="49" cy="47" r="4" fill="#0b2037" stroke="#fff" strokeWidth="2"/><circle cx="77" cy="47" r="4" fill="#0b2037" stroke="#fff" strokeWidth="2"/></svg>
          <h1 id="login-title" aria-label="MINEFLEET 360">MineFleet<span>360</span></h1>
          <p>Une solution DSIG CONSULTING</p>
        </header>
        <div className="login-premium-secure"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="M12 3 21 7v5c0 5-9 9-9 9s-9-4-9-9V7z M8 12l3 3 5-6"/></svg>Connexion sécurisée</div>
        {challenge ? (
          <>
            <p className="muted">Double authentification : saisissez le code affiché par votre application.</p>
            <label>
              Code de vérification
              <input
                name="code"
                autoComplete="one-time-code"
                inputMode="text"
                required
                autoFocus
                minLength={6}
                maxLength={20}
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
            </label>
            <p className="muted small">
              Téléphone indisponible ? Saisissez l'un de vos codes de récupération (format XXXXX-XXXXX).
            </p>
          </>
        ) : (
          <>
            <p className="muted">Connexion à votre espace de travail</p>
            <label>
              Code de l'espace de travail
              <input
                name="workspace"
                autoComplete="organization"
                required
                value={workspace}
                onChange={(e) => setWorkspace(e.target.value)}
              />
            </label>
            <label>
              Adresse e-mail
              <input
                name="email"
                type="email"
                autoComplete="username"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </label>
            <label>
              Mot de passe
              <input
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            <button type="button" className="login-premium-toggle" aria-pressed={showPassword} onClick={() => setShowPassword(!showPassword)}>{showPassword ? "Masquer le mot de passe" : "Afficher le mot de passe"}</button>
          </>
        )}
        {error !== null && <ErrorMessage error={error} />}
        <button type="submit" className="primary" disabled={submitting}>
          {submitting ? "Vérification…" : challenge ? "Valider le code" : "Se connecter"}
        </button>
        {challenge ? (
          <button
            type="button"
            className="link"
            onClick={() => {
              setChallenge(null);
              setCode("");
              setError(null);
            }}
          >
            Recommencer la connexion
          </button>
        ) : (
          <Link to="/mot-de-passe-oublie">Mot de passe oublié ?</Link>
        )}
        <footer className="login-premium-credit">Conçu et développé par <a href="https://dsig-consulting.com">DSIG CONSULTING</a></footer>
      </form>
    </main>
  );
}
