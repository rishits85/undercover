import { type SyntheticEvent, useState } from "react";
import {
  type AllowedModel,
  type Margins,
  type Settings,
  type SettingsValues,
  api,
} from "../api";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { Message } from "../components/Message";
import { PageHeader } from "../components/PageHeader";
import { money, when } from "../format";
import { useSignedIn } from "../signedIn";
import { type Theme, chooseTheme, savedTheme } from "../theme";
import { useLoad } from "../useLoad";

// Each measure's noise and tolerance, shown in the unit a handler reads it in:
// accuracy in percentage points, the grade in points from 0 to 3, and cost and
// time as a percentage of the old value.
const MEASURES: {
  key: keyof Margins;
  label: string;
  unit: string;
  scale: number;
}[] = [
  { key: "accuracy", label: "Accuracy", unit: "points", scale: 100 },
  { key: "grade", label: "Grade", unit: "of 3", scale: 1 },
  { key: "cost_per_claim", label: "Cost per claim", unit: "%", scale: 100 },
  { key: "seconds_per_claim", label: "Time per claim", unit: "%", scale: 100 },
];

const THEMES: { value: Theme; label: string }[] = [
  { value: "system", label: "Same as the computer" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

function valuesOf(settings: Settings): SettingsValues {
  return {
    approval_limit: settings.approval_limit,
    objectives: settings.objectives,
    noise: settings.noise,
    tolerance: settings.tolerance,
    round_spending_limit: settings.round_spending_limit,
    improver_concurrency: settings.improver_concurrency,
  };
}

const rounded = (value: number) => Math.round(value * 10000) / 10000;

export function SettingsPage() {
  const settings = useLoad(api.getSettings);
  const changes = useLoad(api.listSettingsChanges);
  const models = useLoad(api.listModels);
  const reload = () => {
    settings.reload();
    changes.reload();
  };

  return (
    <>
      <PageHeader
        title="Settings"
        description="The rules the platform works to: the approval limit, and what the improver must reach and may spend. Only a handler who can sign off payouts over the limit can change them, and each change is recorded."
      />
      {settings.data ? (
        <SettingsForm
          key={settings.data.settings_id}
          settings={settings.data}
          onSaved={reload}
        />
      ) : (
        <section className="panel">
          <Message error={settings.error} />
        </section>
      )}
      <section className="panel" aria-labelledby="models-title">
        <h2 id="models-title">Models the claim agent may use</h2>
        <p className="muted">
          Set in <code>data/models.json</code>. The improver can choose only
          from these, and they can&apos;t be changed here.
        </p>
        {models.data ? (
          <ModelTable models={models.data} />
        ) : (
          <Message error={models.error} />
        )}
      </section>
      <Appearance />
      <section className="panel table-scroll" aria-labelledby="changes-title">
        <h2 id="changes-title">Changes</h2>
        {changes.data ? (
          <ChangeTable changes={changes.data} />
        ) : (
          <Message error={changes.error} />
        )}
      </section>
    </>
  );
}

function SettingsForm({
  settings,
  onSaved,
}: Readonly<{ settings: Settings; onSaved: () => void }>) {
  const { handler, approval_limit } = useSignedIn();
  const [values, setValues] = useState(() => valuesOf(settings));
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);
  const canChange = handler.can_approve_over_limit;

  const number = (
    label: string,
    value: number,
    change: (value: number) => void,
    unit: string,
  ) => (
    <label className="setting">
      <span>{label}</span>
      <span className="setting-input">
        <input
          type="number"
          aria-label={label}
          step="any"
          min={0}
          value={value}
          onChange={(event) => {
            change(Number(event.target.value));
          }}
        />
        <span className="muted">{unit}</span>
      </span>
    </label>
  );

  const margin =
    (kind: "noise" | "tolerance", key: keyof Margins, scale: number) =>
    (value: number) => {
      setValues((current) => ({
        ...current,
        [kind]: { ...current[kind], [key]: rounded(value / scale) },
      }));
    };

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setConfirming(true);
  }

  function save() {
    setConfirming(false);
    setSaving(true);
    setError(undefined);
    api.updateSettings(values).then(onSaved, (reason: unknown) => {
      setError(reason instanceof Error ? reason.message : "Saving failed");
      setSaving(false);
    });
  }

  return (
    <section className="panel" aria-labelledby="settings-title">
      <h2 id="settings-title">Platform settings</h2>
      <p className="muted small">
        Last changed by {settings.changed_by} at {when(settings.changed_at)}.
      </p>
      {!canChange && (
        <p className="notice" role="note">
          {handler.name} can&apos;t sign off payouts over{" "}
          {money(approval_limit)}, so can&apos;t change settings. A senior
          handler can.
        </p>
      )}
      <form onSubmit={submit}>
        <fieldset className="settings-form" disabled={!canChange || saving}>
          <div className="settings-group">
            <h3>Payouts</h3>
            {number(
              "Approval limit",
              values.approval_limit,
              (value) => {
                setValues({ ...values, approval_limit: value });
              },
              "US dollars",
            )}
          </div>
          <div className="settings-group">
            <h3>Business objectives on the held-out set</h3>
            {number(
              "Accuracy at least",
              rounded(values.objectives.accuracy * 100),
              (value) => {
                setValues({
                  ...values,
                  objectives: { ...values.objectives, accuracy: value / 100 },
                });
              },
              "%",
            )}
            {number(
              "Grade at least",
              values.objectives.grade,
              (value) => {
                setValues({
                  ...values,
                  objectives: { ...values.objectives, grade: value },
                });
              },
              "of 3",
            )}
          </div>
          <div className="settings-group settings-wide">
            <h3>Noise and tolerance</h3>
            <p className="muted small">
              A new version is kept when it meets the objectives, at least one
              measure improves by more than its noise and none gets worse by
              more than its tolerance.
            </p>
            <table className="table settings-table">
              <thead>
                <tr>
                  <th>Measure</th>
                  <th className="num">Noise</th>
                  <th className="num">Tolerance</th>
                </tr>
              </thead>
              <tbody>
                {MEASURES.map(({ key, label, unit, scale }) => (
                  <tr key={key}>
                    <td>{label}</td>
                    <td className="num">
                      {number(
                        `${label} noise`,
                        rounded(values.noise[key] * scale),
                        margin("noise", key, scale),
                        unit,
                      )}
                    </td>
                    <td className="num">
                      {number(
                        `${label} tolerance`,
                        rounded(values.tolerance[key] * scale),
                        margin("tolerance", key, scale),
                        unit,
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="settings-group">
            <h3>Improvement rounds</h3>
            {number(
              "Spending limit for each round",
              values.round_spending_limit,
              (value) => {
                setValues({ ...values, round_spending_limit: value });
              },
              "US dollars",
            )}
            {number(
              "Claim agents at once in its evaluations",
              values.improver_concurrency,
              (value) => {
                setValues({ ...values, improver_concurrency: value });
              },
              "1 to 25",
            )}
          </div>
        </fieldset>
        {canChange && (
          <div className="form-actions">
            <button type="submit" disabled={saving}>
              Save settings
            </button>
          </div>
        )}
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
      </form>
      {confirming && (
        <ConfirmDialog
          title="Save the new settings?"
          confirmLabel="Save settings"
          onConfirm={save}
          onCancel={() => {
            setConfirming(false);
          }}
        >
          <p>
            The approval limit applies to decisions recorded from now on. A
            round already open keeps the settings it started with.
          </p>
        </ConfirmDialog>
      )}
    </section>
  );
}

function ModelTable({ models }: Readonly<{ models: AllowedModel[] }>) {
  return (
    <table className="table">
      <thead>
        <tr>
          <th>Model</th>
          <th>Reasoning efforts</th>
          <th className="num">Input, per million tokens</th>
          <th className="num">Output, per million tokens</th>
        </tr>
      </thead>
      <tbody>
        {models.map((model) => (
          <tr key={model.model}>
            <td className="mono">{model.model}</td>
            <td>{model.reasoning_efforts.join(", ")}</td>
            <td className="num mono">{money(model.input_price)}</td>
            <td className="num mono">{money(model.output_price)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Appearance() {
  const [theme, setTheme] = useState(savedTheme);
  return (
    <section className="panel" aria-labelledby="appearance-title">
      <h2 id="appearance-title">Appearance</h2>
      <p className="muted">Kept in this browser only.</p>
      <div className="radio-row" role="radiogroup" aria-label="Appearance">
        {THEMES.map(({ value, label }) => (
          <label key={value} className="radio">
            <input
              type="radio"
              name="theme"
              value={value}
              checked={theme === value}
              onChange={() => {
                setTheme(value);
                chooseTheme(value);
              }}
            />
            {label}
          </label>
        ))}
      </div>
    </section>
  );
}

function ChangeTable({ changes }: Readonly<{ changes: Settings[] }>) {
  return (
    <table className="table">
      <thead>
        <tr>
          <th>Changed</th>
          <th>By</th>
          <th className="num">Approval limit</th>
          <th className="num">Accuracy at least</th>
          <th className="num">Grade at least</th>
          <th className="num">Round spending limit</th>
          <th className="num">Agents at once</th>
        </tr>
      </thead>
      <tbody>
        {changes.map((change) => (
          <tr key={change.settings_id}>
            <td className="nowrap">{when(change.changed_at)}</td>
            <td>{change.changed_by}</td>
            <td className="num mono">{money(change.approval_limit)}</td>
            <td className="num mono">
              {rounded(change.objectives.accuracy * 100)}%
            </td>
            <td className="num mono">{change.objectives.grade}</td>
            <td className="num mono">{money(change.round_spending_limit)}</td>
            <td className="num mono">{change.improver_concurrency}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
