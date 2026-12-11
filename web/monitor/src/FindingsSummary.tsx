import type { FindingsReport } from "./api";

const categories = [
  {
    name: "Modernization",
    rules: {
      "java:S4488": "HTTP mapping annotations",
      "java:S5738": "Deprecated APIs",
      "java:S6813": "Constructor injection",
      "java:S2143": "Java date and time API",
      "java:S6126": "Text blocks",
    },
  },
  {
    name: "Test idioms",
    rules: {
      "java:S5838": "AssertJ assertions",
      "java:S5786": "JUnit test visibility",
      "java:S8924": "Mockito static imports",
    },
  },
  {
    name: "General cleanup",
    rules: {
      "java:S1068": "Unused private fields",
      "java:S1117": "Shadowed fields",
      "java:S1118": "Utility class constructors",
      "java:S112": "Generic exceptions",
      "java:S1128": "Unused imports",
      "java:S1130": "Unnecessary throws declarations",
      "java:S1135": "TODOs",
      "java:S116": "Field naming",
      "java:S117": "Local variable naming",
      "java:S1170": "Static constants",
      "java:S1172": "Unused parameters",
      "java:S125": "Commented-out code",
      "java:S1854": "Unused assignments",
      "java:S1940": "Boolean simplification",
      "java:S4144": "Duplicate implementations",
    },
  },
  {
    name: "Correctness and application behavior",
    rules: {
      "java:S2259": "Nullable lookups",
      "java:S3011": "Reflection accessibility",
      "java:S3752": "Allowed HTTP methods",
      "java:S8688": "Clocks and time zones",
      "java:S8975": "JPA merge results",
      "java:S8989": "Transaction rollback",
    },
  },
  {
    name: "Security review",
    rules: {
      "java:S2077": "Dynamic queries",
      "java:S4502": "CSRF protection",
      "java:S4507": "Debug behavior",
      "java:S5122": "CORS",
      "java:S5344": "Password encoding",
    },
  },
] satisfies { name: string; rules: Record<string, string> }[];

const ruleGroups = new Map(
  categories.flatMap(({ name, rules }) =>
    Object.entries(rules).map(
      ([rule, title]) => [rule, { name, title }] as const,
    ),
  ),
);
const otherSonar = "Other SonarQube findings";
const otherAnalyzers = "Other findings";

export function FindingsSummary({
  findings,
}: {
  findings: FindingsReport["findings"];
}) {
  const groups = new Map<string, Map<string, number>>();
  let sonarCount = 0;
  let sonarCoverageGap = false;
  for (const finding of findings) {
    if (finding.analyzer === "sonarqube") {
      if (finding.fingerprint === "sonarqube:coverage") {
        sonarCoverageGap = true;
        continue;
      }
      sonarCount++;
    }
    const match =
      finding.analyzer === "sonarqube"
        ? ruleGroups.get(finding.rule)
        : undefined;
    const name =
      match?.name ??
      (finding.analyzer === "sonarqube" ? otherSonar : otherAnalyzers);
    const title =
      match?.title || finding.rule || finding.analyzer || "Unclassified";
    const examples = groups.get(name) ?? new Map<string, number>();
    examples.set(title, (examples.get(title) ?? 0) + 1);
    groups.set(name, examples);
  }
  return (
    <>
      {sonarCount > 0 && (
        <p className="findings-summary">
          {sonarCount} remaining SonarQube{" "}
          {sonarCount === 1 ? "finding" : "findings"}
        </p>
      )}
      {sonarCoverageGap && (
        <p className="findings-summary">
          SonarQube coverage could not be confirmed.
        </p>
      )}
      {groups.size > 0 ? (
        <table
          className="version-summary findings-groups"
          aria-label="Findings by category"
        >
          <thead>
            <tr>
              <th scope="col">Category</th>
              <th scope="col">Findings</th>
              <th scope="col">Examples</th>
            </tr>
          </thead>
          <tbody>
            {[
              ...categories.map(({ name }) => name),
              otherSonar,
              otherAnalyzers,
            ].map((name) => {
              const examples = groups.get(name);
              if (!examples) return null;
              const count = [...examples.values()].reduce(
                (sum, value) => sum + value,
                0,
              );
              const topExamples = [...examples]
                .sort(([, a], [, b]) => b - a)
                .slice(0, 3)
                .map(([title]) => title)
                .join(", ");
              return (
                <tr key={name}>
                  <th scope="row">{name}</th>
                  <td>{count}</td>
                  <td>{topExamples}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        !sonarCoverageGap && <p>No remaining findings were recorded.</p>
      )}
    </>
  );
}
