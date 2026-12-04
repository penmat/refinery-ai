# Newbee Mall MyBatis startup regression

`NewbeeMallStartupTest.java` is byte-identical to the probe executed against the actual Newbee Mall application. It starts `ltd.newbee.mall.NewBeeMallApplication` with its normal component scan. The sole replacement bean is a datasource that counts connection attempts and throws before opening a connection. Original datasource credentials are not loaded; SQL initialization is disabled.

The three JUnit tests verify:

- Nine actual mappers, 98 original mapped statement IDs, eight non-mocked services and fifteen controllers.
- HTTP 200 and rendered Thymeleaf titles/forms for `/login`, `/register` and `/admin/login`.
- Anonymous HTTP 302 redirects from `/shop-cart` and `/orders` to `/login`, and from `/admin/index` and `/admin/goods` to `/admin/login`.

Every test requires zero database connection attempts. This does not validate SQL execution, authenticated workflows, order/cart behavior or comprehensive security correctness. The application originally had no tests.

## Reproduce

Use disposable copies of the migrated Newbee Mall application with Java 21 and Boot 3.5.16. The recorded baseline is commit `193592d233585623d3a552b13ad42b0ce194c7ca` with MyBatis starter 2.2.2. The recorded candidate is `167fe56fd2246b4d2ebb72bdd78f6da3d70d287e`; its only change is the POM property `mybatis.start.version` to 3.0.5. Both commits are retained in `.refinery/real-project-runs/newbee-mall-companions/repository`.

Before changing the baseline dependency, generate its component inventory. Pass the baseline checkout and an absolute evidence directory:

```sh
python3 - BASELINE_CHECKOUT /absolute/evidence <<'PY'
import json, re, sys, xml.etree.ElementTree as ET
from pathlib import Path
root, output = map(Path, sys.argv[1:])
java = root / 'src/main/java'
result = {key: [] for key in ('mappers', 'services', 'controllers', 'mappedStatements')}
for path in sorted(java.rglob('*.java')):
    text = path.read_text()
    name = str(path.relative_to(java)).removesuffix('.java').replace('/', '.')
    if '/dao/' in str(path): result['mappers'].append(name)
    if re.search(r'@Service\b', text): result['services'].append(name)
    if re.search(r'@(?:Rest)?Controller\b', text): result['controllers'].append(name)
for path in sorted((root / 'src/main/resources/mapper').glob('*.xml')):
    mapper = ET.parse(path).getroot()
    result['mappedStatements'] += [mapper.attrib['namespace'] + '.' + node.attrib['id']
        for node in mapper if node.tag in {'select', 'insert', 'update', 'delete'}]
output.mkdir(parents=True, exist_ok=True)
(output / 'baseline.json').write_text(json.dumps(result, indent=2))
PY
```

Copy the Java fixture into each disposable checkout at `src/test/java/refinery/verification/NewbeeMallStartupTest.java`. Use separate evidence directories containing the same baseline JSON. From each checkout, with `JAVA_HOME` selecting JDK 21, run:

```sh
mvn --batch-mode --no-transfer-progress test \
  -Dtest=refinery.verification.NewbeeMallStartupTest \
  -DfailIfNoTests=true -DskipTests=false -Dmaven.test.skip=false \
  -Drefinery.artifacts=/absolute/evidence
```

The baseline fails before any test method with `Invalid value type for attribute 'factoryBeanObjectType': java.lang.String`. The candidate passes all three named tests with no failures, errors or skips. Check `runtime.json`, `database-isolation.json`, `components.json`, the page/redirect JSON and HTML artifacts, and the exact Surefire suite. Both runs must report zero connection attempts. Application sources/resources must remain unchanged apart from adding this test to the disposable copies.

Recorded execution evidence, frozen harnesses and source hashes are retained under `.refinery/real-project-runs/newbee-mall-companions/{red-startup-final,green-startup}` and `verification-summary.json`. The production replay preserved all 88 Java files and 410 resources byte-for-byte.
