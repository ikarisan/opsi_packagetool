# Beispielprodukte

Drei kleine, fertig ausgefüllte Produkte zum Anfangen. Das Framework bringt bewusst **keine**
eigenen Produkte mit: Welche Programme du auf deinem opsi-Server ausrollst, ist deine Sache
und gehört in ein eigenes Repository unter `products/`.

| Beispiel | Typ | Zeigt |
|---|---|---|
| [`notepadplusplus`](notepadplusplus/product.toml) | `msi` | Versionsprüfung und Download-Adresse über die GitHub-Releases-API, MSI-Eigenschaften, Features |
| [`git-scm`](git-scm/product.toml) | `inno` | Inno-Schalter, Erkennung über `versionCommand`, eine Versionsnummer mit `checkReplace` umbauen |
| [`windows-update-msu`](windows-update-msu/product.toml) | `msu` | Erkennung über die CBS-Paketidentität, Neustartverhalten |

## Ausprobieren

1. Ein Beispiel nach `products/<id>/` kopieren, etwa
   `xcopy /e /i examples\notepadplusplus products\notepadplusplus` (oder in der Shell
   `cp -r examples/notepadplusplus products/`).
2. Im Panel *Versionen prüfen*, *Von URL laden* und *Analysieren* ausführen.
   Das Beispiel `windows-update-msu` legst du dagegen über *Produkt → MSU-Update verwalten* an.
3. Die Beispiele sind Vorlagen: Anzeigename, `id` und Erkennung an dein Programm anpassen.

## Eigene Produkte versionieren

`products/` ist im Framework-Repository ausgenommen. Leg dafür ein eigenes Repository an und
klone es in diesen Ordner (`git clone <adresse> products`); das geht nur in einen leeren oder
fehlenden Ordner. Eine `products.toml` im Wurzelverzeichnis des Produkte-Repositorys nennt die
Framework-Version, ab der es sich bauen lässt:

```toml
[products]
requires_framework = "1.3.0"
```

Das Panel warnt beim Start, wenn das Framework älter ist. Alles Weitere steht in `docs/pakete-erstellen.md`,
Abschnitt „Eigene Produkte“.
