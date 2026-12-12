import React, { useState } from 'react';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { Bot, FileAudio, PhoneForwarded, ShieldCheck } from 'lucide-react';
import { useAuth } from '../../auth/AuthProvider';
import { auth as authApi } from '../../api/endpoints';
import { useMutation } from '../../hooks/useApi';
import { Button, ErrorState, Field, Input, Logo } from '../../components/ui';
import { BRAND } from '../../lib/brand';

/**
 * Sign-in, registration and password reset.
 *
 * Validation messages come from the API, which owns the password policy, so
 * the rules cannot drift between the two sides.
 */

/** The server's password policy, stated where a password is chosen. */
const PASSWORD_HINT = 'At least 10 characters, combining three of: lowercase, uppercase, digits, symbols.';

/** What the platform does, each line a capability that ships in it. */
const HIGHLIGHTS = [
  { icon: Bot, title: 'Assistants that follow your playbook', body: 'Write the system prompt once; every call follows it and returns the structured outputs you define.' },
  { icon: PhoneForwarded, title: 'Warm transfer to your team', body: 'The assistant transfers to a person on your own phone system when the caller is ready.' },
  { icon: FileAudio, title: 'Every call on the record', body: 'Recordings, transcripts and outcomes for every attempt, searchable by number.' },
  { icon: ShieldCheck, title: 'Caller-ID you can trust', body: 'Number reputation is scored and rotated automatically, with a do-not-call list enforced.' },
];

const linkClass = 'font-medium text-foreground underline-offset-4 hover:underline';

function AuthLayout({ title, description, children, footer }) {
  return (
    <div className="grid min-h-screen bg-background lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]">
      <div className="flex flex-col px-4 py-6 sm:px-8">
        <Link to="/login" className="flex w-fit items-center gap-2.5 rounded-md">
          <Logo />
          <span className="text-sm font-semibold tracking-tight">{BRAND.name}</span>
        </Link>

        <div className="flex flex-1 items-center justify-center py-10">
          <div className="w-full max-w-sm">
            <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
            <p className="mt-1.5 text-sm text-muted-foreground">{description}</p>
            <div className="mt-7">{children}</div>
            {footer && <p className="mt-6 text-sm text-muted-foreground">{footer}</p>}
          </div>
        </div>
      </div>

      <aside className="relative hidden overflow-hidden border-l border-border bg-surface lg:flex lg:flex-col lg:justify-center lg:px-14 xl:px-20">
        <div className="bg-grid pointer-events-none absolute inset-0 [mask-image:radial-gradient(ellipse_at_center,black_30%,transparent_75%)]" aria-hidden />
        <div className="relative max-w-lg">
          <p className="inline-flex items-center gap-2 rounded-full border border-border bg-card px-2.5 py-1 text-xs font-medium text-muted-foreground shadow-xs">
            <span className="h-1.5 w-1.5 rounded-full bg-brand" aria-hidden />
            Voice AI platform
          </p>
          <h2 className="mt-5 text-3xl font-semibold leading-tight tracking-tight">{BRAND.tagline}</h2>
          <ul className="mt-10 space-y-6">
            {HIGHLIGHTS.map(({ icon: Icon, title: heading, body }) => (
              <li key={heading} className="flex gap-4">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border bg-card shadow-xs">
                  <Icon className="h-4 w-4 text-brand" aria-hidden />
                </span>
                <div>
                  <p className="text-sm font-medium">{heading}</p>
                  <p className="mt-0.5 text-sm leading-relaxed text-muted-foreground">{body}</p>
                </div>
              </li>
            ))}
          </ul>
        </div>
      </aside>
    </div>
  );
}

export function LoginPage() {
  const { login, isAuthenticated } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState({ email: '', password: '' });

  const { mutate, isPending, error } = useMutation(
    () => login(form.email, form.password),
    { onSuccess: () => navigate('/', { replace: true }) },
  );

  if (isAuthenticated) return <Navigate to="/" replace />;

  return (
    <AuthLayout
      title="Sign in"
      description="Access your calling workspace."
      footer={
        <>
          New here?{' '}
          <Link to="/register" className={linkClass}>
            Create an organisation
          </Link>
        </>
      }
    >
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          mutate().catch(() => {});
        }}
      >
        <ErrorState error={error} />

        <Field label="Email" required>
          <Input className="h-10"
            type="email"
            autoComplete="email"
            required
            value={form.email}
            onChange={(event) => setForm({ ...form, email: event.target.value })}
          />
        </Field>

        <Field label="Password" required>
          <Input className="h-10"
            type="password"
            autoComplete="current-password"
            required
            value={form.password}
            onChange={(event) => setForm({ ...form, password: event.target.value })}
          />
        </Field>

        <div className="flex justify-end">
          <Link to="/forgot-password" className="text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline">
            Forgot your password?
          </Link>
        </div>

        <Button type="submit" size="lg" className="w-full" isPending={isPending}>
          Sign in
        </Button>
      </form>
    </AuthLayout>
  );
}

export function RegisterPage() {
  const { register, isAuthenticated } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState({
    organisation_name: '',
    full_name: '',
    email: '',
    password: '',
  });

  const { mutate, isPending, error } = useMutation(() => register(form), {
    onSuccess: () => navigate('/', { replace: true }),
  });
  const fieldErrors = error?.fieldErrors || {};

  if (isAuthenticated) return <Navigate to="/" replace />;

  return (
    <AuthLayout
      title="Create your organisation"
      description="You will be its first administrator."
      footer={
        <>
          Already have an account?{' '}
          <Link to="/login" className={linkClass}>
            Sign in
          </Link>
        </>
      }
    >
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          mutate().catch(() => {});
        }}
      >
        {!error?.isValidation && <ErrorState error={error} />}

        <Field label="Organisation name" error={fieldErrors.organisation_name}>
          <Input className="h-10"
            value={form.organisation_name}
            placeholder="Acme Solar"
            onChange={(event) => setForm({ ...form, organisation_name: event.target.value })}
          />
        </Field>

        <Field label="Your name" error={fieldErrors.full_name}>
          <Input className="h-10"
            autoComplete="name"
            value={form.full_name}
            onChange={(event) => setForm({ ...form, full_name: event.target.value })}
          />
        </Field>

        <Field label="Email" required error={fieldErrors.email}>
          <Input className="h-10"
            type="email"
            autoComplete="email"
            required
            value={form.email}
            onChange={(event) => setForm({ ...form, email: event.target.value })}
          />
        </Field>

        <Field
          label="Password"
          required
          error={fieldErrors.password || (error?.isValidation ? error.message : undefined)}
          hint={PASSWORD_HINT}
        >
          <Input className="h-10"
            type="password"
            autoComplete="new-password"
            required
            value={form.password}
            onChange={(event) => setForm({ ...form, password: event.target.value })}
          />
        </Field>

        <Button type="submit" size="lg" className="w-full" isPending={isPending}>
          Create organisation
        </Button>
      </form>
    </AuthLayout>
  );
}

export function ForgotPasswordPage() {
  const [email, setEmail] = useState('');
  const [sent, setSent] = useState(false);

  const { mutate, isPending, error } = useMutation(() => authApi.forgotPassword(email), {
    onSuccess: () => setSent(true),
  });

  return (
    <AuthLayout
      title="Reset your password"
      description="We will email you a link to choose a new one."
      footer={
        <Link to="/login" className={linkClass}>
          Back to sign in
        </Link>
      }
    >
      {sent ? (
        // The same message regardless of whether the address has an account —
        // the API is deliberately silent on that, and so is this screen.
        <p className="text-sm text-muted-foreground">
          If that email address has an account, a reset link is on its way. The link
          is valid for one hour.
        </p>
      ) : (
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            mutate().catch(() => {});
          }}
        >
          <ErrorState error={error} />
          <Field label="Email" required>
            <Input className="h-10"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </Field>
          <Button type="submit" size="lg" className="w-full" isPending={isPending}>
            Send reset link
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}

export function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const token = searchParams.get('token') || '';
  const [password, setPassword] = useState('');

  const { mutate, isPending, error } = useMutation(
    () => authApi.resetPassword(token, password),
    { onSuccess: () => navigate('/login', { replace: true }) },
  );

  return (
    <AuthLayout title="Choose a new password" description="Then sign in with it.">
      {!token ? (
        <p className="text-sm text-muted-foreground">
          This link is missing its reset token.{' '}
          <Link to="/forgot-password" className={linkClass}>
            Request a new one
          </Link>
          .
        </p>
      ) : (
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            mutate().catch(() => {});
          }}
        >
          <ErrorState error={error} />
          <Field
            label="New password"
            required
            hint={PASSWORD_HINT}
          >
            <Input className="h-10"
              type="password"
              autoComplete="new-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </Field>
          <Button type="submit" size="lg" className="w-full" isPending={isPending}>
            Set new password
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
