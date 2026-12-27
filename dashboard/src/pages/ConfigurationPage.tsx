import { type ConfigurationVersion, api } from "../api";
import { VersionChip } from "../components/Chips";
import { Message } from "../components/Message";
import { when } from "../format";
import { useLoad } from "../useLoad";

// The claim agent's configuration: its instructions, model and reasoning effort,
// kept in versions. A version exists once a handler approves it.
export function ConfigurationPage() {
  const { data, error } = useLoad(api.listConfigurationVersions);
  const current = data?.find((version) => version.current);

  return (
    <>
      <h1>Configuration</h1>
      <p className="lead">
        What the claim agent works from: its instructions, its model and its
        reasoning effort, in versions. Every dispatch and evaluation started
        here uses the current version. The policy wording and the claims manual
        aren&apos;t part of it: the agent looks them up a section at a time.
      </p>
      {data && current ? (
        <>
          <CurrentVersion version={current} />
          <section
            className="panel table-scroll"
            aria-labelledby="versions-title"
          >
            <h2 id="versions-title">Versions</h2>
            <VersionTable versions={data} />
          </section>
        </>
      ) : (
        <section className="panel">
          <Message error={error} />
        </section>
      )}
    </>
  );
}

function CurrentVersion({
  version,
}: Readonly<{ version: ConfigurationVersion }>) {
  return (
    <section className="panel" aria-labelledby="current-title">
      <h2 id="current-title">Current version: version {version.version}</h2>
      <dl className="facts">
        <div>
          <dt>Model</dt>
          <dd className="mono">{version.model}</dd>
        </div>
        <div>
          <dt>Reasoning effort</dt>
          <dd>{version.reasoning_effort}</dd>
        </div>
        <div>
          <dt>Approved by</dt>
          <dd>
            {version.approved_by}, {when(version.approved_at)}
          </dd>
        </div>
      </dl>
      <h3 className="instructions-title">Instructions</h3>
      <pre className="instructions">{version.instructions}</pre>
    </section>
  );
}

function VersionTable({
  versions,
}: Readonly<{ versions: ConfigurationVersion[] }>) {
  return (
    <table className="table">
      <thead>
        <tr>
          <th className="num">Version</th>
          <th>State</th>
          <th>Model</th>
          <th>What changed</th>
          <th>Reason</th>
          <th>Proposed by</th>
          <th>Approved by</th>
        </tr>
      </thead>
      <tbody>
        {versions.map((version) => (
          <tr key={version.version}>
            <td className="num mono">{version.version}</td>
            <td>
              <VersionChip status={version.status} current={version.current} />
            </td>
            <td className="small">
              <span className="mono">{version.model}</span> (
              {version.reasoning_effort})
            </td>
            <td>{version.what_changed}</td>
            <td className="small">{version.reason}</td>
            <td>{version.proposed_by}</td>
            <td className="nowrap">
              {version.approved_by}
              <div className="muted small">{when(version.approved_at)}</div>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
