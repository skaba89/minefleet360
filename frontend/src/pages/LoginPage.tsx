import { useState, type FormEvent } from "react";
import { Link, Navigate } from "react-router";

import { useAuth, type MfaChallenge } from "../auth/AuthContext";
import { ErrorMessage } from "../components/common";
import "./LoginPage.css";

const ICONS = {
  truck: "M2 8h12l3-3h4v3h-4 M2 8l2 6h10l3-6 M17 8h3l2 5v3h-3 M7 16a2 2 0 1 0 .1 0 M16 16a2 2 0 1 0 .1 0 M9 17h5",
  helmet: "M2 17h20v2H2z M4 17a8 8 0 0 1 16 0 M10 9V6h4v3 M10 9v4 M14 9v4",
  chart: "M4 20v-5 M9 20v-8 M14 20V9 M19 20V4 M2 20h20",
  pin: "M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0z M15 10a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
  network: "M7 17a2 2 0 1 1-4 0 2 2 0 0 1 4 0z M13 11a2 2 0 1 1-4 0 2 2 0 0 1 4 0z M21 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0z M20 18a2 2 0 1 1-4 0 2 2 0 0 1 4 0z M6.5 15.5l3-3 M13 10l4-2 M12.5 12.5l4 4",
  layers: "M12 3l10 5-10 5L2 8z M2 12l10 5 10-5 M2 16l10 5 10-5",
  mail: "M3 5h18v14H3z M3 6l9 7 9-7",
  lock: "M5 11h14v10H5z M8 11V7a4 4 0 0 1 8 0v4 M12 15v2",
  shield: "M12 2l8 3v6c0 6-8 11-8 11S4 17 4 11V5z M8.5 11.5l2.5 2.5 4.5-5",
  enter: "M9 4h9a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H9 M2 12h12 M10 8l4 4-4 4",
  key: "M21 3l-9 9 M17 7l3 3 M12 15a4.5 4.5 0 1 1-3-3.5",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0z M9 9a3 3 0 1 1 4 3c-1 .5-1 1-1 2 M12 17v.2",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
  eyeOff: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0 M4 20L20 4",
} as const;

function Glyph({ name }: { name: keyof typeof ICONS }) {
  return (
    <svg className="icon" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={ICONS[name]} />
    </svg>
  );
}

const DOMAINS: { icon: keyof typeof ICONS; title: string; text: string }[] = [
  { icon: "truck", title: "Gestion de flotte", text: "Suivi, disponibilité et performance" },
  { icon: "helmet", title: "Opérations minières", text: "Planification, exécution et contrôle" },
  { icon: "chart", title: "Performance & productivité", text: "Indicateurs d'exploitation" },
  { icon: "pin", title: "Géolocalisation & traçabilité", text: "Suivi des engins et des flux" },
  { icon: "network", title: "Exploitation digitale", text: "Données, alertes et décisions" },
];

export function LoginPage() {
  const { status, login, verifyMfa } = useAuth();
  const [workspace, setWorkspace] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [challenge, setChallenge] = useState<MfaChallenge | null>(null);
  const [code, setCode] = useState("");
  const [showPassword, setShowPassword] = useState(false);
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
        // Code déjà saisi : deuxième étape enchaînée. Le serveur vérifie toujours les deux facteurs.
        if (next && code.trim()) await verifyMfa(next, code);
        setCode("");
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
    <main className="login-mine">
      <section className="lm-intro" aria-label="Présentation">
        <p className="lm-claim">
          Plateforme de gestion intelligente des flottes <span>et opérations minières</span>
        </p>
        <ul>
          {DOMAINS.map((d) => (
            <li key={d.title}>
              <span className="lm-tile"><Glyph name={d.icon} /></span>
              <span><strong>{d.title}</strong>{d.text}</span>
            </li>
          ))}
        </ul>
      </section>
      <form className="lm-card" onSubmit={(e) => void submit(e)} aria-labelledby="login-title" aria-busy={submitting}>
        <h1 id="login-title"><img src="/assets/minefleet360-logo.webp" alt="MINEFLEET 360" width="363" height="154" /></h1>
        <p className="lm-by">Une solution <strong>DSIG CONSULTING</strong></p>
        <p className="lm-secure"><span><Glyph name="shield" />{challenge ? "Double authentification" : "Connexion sécurisée"}</span></p>
        {challenge ? (
          <>
            <p className="lm-hint">Saisissez le code affiché par votre application.</p>
            <div className="lm-field">
              <label htmlFor="lm-code"><Glyph name="shield" />Code de vérification</label>
              <input
                id="lm-code"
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
            </div>
            <p className="lm-hint">
              Téléphone indisponible ? Saisissez l'un de vos codes de récupération (format XXXXX-XXXXX).
            </p>
          </>
        ) : (
          <>
            <div className="lm-field">
              <label htmlFor="lm-workspace"><Glyph name="layers" />Code de l'espace de travail</label>
              <input
                id="lm-workspace"
                name="workspace"
                autoComplete="organization"
                placeholder="Saisissez votre espace de travail"
                required
                value={workspace}
                onChange={(e) => setWorkspace(e.target.value)}
              />
            </div>
            <div className="lm-field">
              <label htmlFor="lm-email"><Glyph name="mail" />Adresse e-mail</label>
              <input
                id="lm-email"
                name="email"
                type="email"
                autoComplete="username"
                placeholder="exemple@votreentreprise.com"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>
            <div className="lm-field lm-password">
              <label htmlFor="lm-password"><Glyph name="lock" />Mot de passe</label>
              <input
                id="lm-password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                placeholder="Entrez votre mot de passe"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              <button type="button" onClick={() => setShowPassword((v) => !v)}>
                <Glyph name={showPassword ? "eye" : "eyeOff"} />
                <span className="lm-sr">{showPassword ? "Masquer le mot de passe" : "Afficher le mot de passe"}</span>
              </button>
            </div>
            <div className="lm-field">
              <label htmlFor="lm-mfa"><Glyph name="shield" />Code MFA <small>(si activé)</small></label>
              <input
                id="lm-mfa"
                name="mfa"
                autoComplete="one-time-code"
                placeholder="Entrez le code à 6 chiffres"
                minLength={6}
                maxLength={20}
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
            </div>
          </>
        )}
        {error !== null && <ErrorMessage error={error} />}
        <button type="submit" className="lm-submit" disabled={submitting}>
          <Glyph name="enter" />
          {submitting ? "Vérification…" : challenge ? "Valider le code" : "Se connecter"}
        </button>
        {challenge ? (
          <button
            type="button"
            className="lm-back"
            onClick={() => {
              setChallenge(null);
              setCode("");
              setError(null);
            }}
          >
            Recommencer la connexion
          </button>
        ) : (
          <div className="lm-links">
            <Link to="/mot-de-passe-oublie"><Glyph name="key" />Mot de passe oublié ?</Link>
            <details>
              <summary><Glyph name="help" />Besoin d'aide ?</summary>
              <p>Contactez l'administrateur de votre espace de travail.</p>
            </details>
          </div>
        )}
        <p className="lm-footer">Conçu et développé par <a href="https://dsig-consulting.com">DSIG CONSULTING</a></p>
      </form>
    </main>
  );
}
