# Private Reality-Testansicht

Stand 13.09.2026. Ein zusätzliches, authentifiziertes Projektfenster zeigt unveränderliche
GLB-Ergebnisse aus dem vorhandenen GeoServer-Dataset `3d-reality-mesh`. Es ist kein Import
in den Core-/Voxel-Modell-Head und verändert den regulären Editor nicht.

Projekt: `prj_ca077b1a27b04d4e97d1c1b6`, **Reality-Test · Museumsinsel Berlin**.
Ansicht: `/ui/project/<project-id>/reality`; Zuordnung für Projektverwalter über `?configure=1`.
Der Cockpit-Link wird nur bei vorhandenen `settings.reality_preview.variants` eingeblendet.

`routes/reality_preview.py` prüft Identität und native Projektberechtigung vor jedem Zugriff.
Zuordnung erfordert zusätzlich `manage` und ein Session-CSRF-Token. Die normale
`update_project_result`-Funktion speichert Referenzen im echten Benutzerkontext.
`services/reality_preview_service.py` erlaubt nur gepinnte Diagnose-GLBs, begrenzt Größe
und prüft SHA-256. Keine fremden URLs, Redirects oder freien Dateipfade. Der Server nutzt
`GEOSERVER_ORCHESTRATOR_INTERNAL_URL` und `REALITY_PREVIEW_GEOSERVER_SERVICE_TOKEN`.
Letzterer wird über Compose aus dem bereits vorhandenen Publication-Lesetoken versorgt.
App und GeoServer teilen jetzt das vorhandene externe Compose-Netz `vectoplan`.

Der Cache unter `instance/reality-preview-cache` ist ersetzbar. Eine neue Quelldatei benötigt
eine neue Referenz/Prüfsumme. Integritätsfehler liefern 502 und werden nicht still durch
eine andere Version ersetzt. Die existierende direkte GeoServer-Zugriffskonfiguration
bleibt eine gesonderte Betriebsgrenze; die App-Rollenprüfung ersetzt sie nicht.

Frontend: `static/js/reality/reality_preview_src.js`, gebündelt als `reality_preview.js`.
Three/OrbitControls/GLTFLoader aus dem bereits installierten Editor-Abhängigkeitsbestand;
kein Editor-Quelltext geändert. Reproduktionsbefehl aus dem Analytics-Verzeichnis:

```javascript
const path = require('path');
const root = path.resolve('../vectoplan-server/services/vectoplan-editor');
require(path.join(root, 'node_modules/esbuild')).buildSync({
  entryPoints: ['../vectoplan-server/services/vectoplan-app/static/js/reality/reality_preview_src.js'],
  outfile: '../vectoplan-server/services/vectoplan-app/static/js/reality/reality_preview.js',
  bundle: true, minify: true, format: 'esm', target: 'es2022',
  nodePaths: [path.join(root, 'node_modules')], legalComments: 'eof'
});
```

Ressourcenbesitzer ist die jeweilige Projektansicht. Höchstens zwölf gepinnte Varianten,
48 MiB je GLB, eingebettete Ressourcen, bis zwölf Bilder und 128 Knoten. Pixelratio maximal
1,5. Ereignisgesteuertes Rendering, kein weiterer RAF-Zyklus und kein Worker. Ein neuer
Abruf bricht den alten Fetch ab; Generationsnummern verwerfen verspätete Parsergebnisse.
Geometrien, Materialien, Texturen und ImageBitmaps werden beim Wechsel freigegeben;
`pagehide` beendet Abruf, Observer, Controls und Renderer. Fehlgeschlagene neue Abrufe
zeigen nicht fälschlich das alte Modell unter einem neuen Namen.

Navigation: Orbit, Pan, Zoom, W/A/S/D/Q/E; keine Kollisions-/Raumsimulation. Die
`LoD2-Basis an/aus`-Taste erleichtert die Prüfung von Flächen, die von einer vereinfachten
Basis verdeckt werden. Unbeobachtete Innenräume sind keine rekonstruierten Räume.

Prüfung: `tests/test_reality_preview.py` plus `tests/test_project_dashboard.py`: 29 Tests
bestanden. Login/Fremdprojekt, CSRF, atomare Manifestablehnung, Pfad-/Größengrenzen und
inkonsistente Quellbytes sind geprüft. Die fünf echten GLBs wurden zusätzlich im Browser
und mit dem unabhängigen glTF-Validator geprüft. Die allgemeine Analytics-Providerintegration
und der produktive Publication-Commit bleiben offen.
