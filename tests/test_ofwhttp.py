"""
Tests fuer den Dateinamen, den ein Server beim Ausliefern nennt.

Im Repository heisst eine Installerdatei ueber alle Versionen gleich -
darauf beruht die Werkzeugkette. Beim Hersteller heisst sie anders, und
dort steckt meist die Version drin. Gibt die Datei selbst keine
brauchbare Versionsangabe her, ist dieser Name der einzige Anhaltspunkt,
der noch bleibt. Er wird deshalb beim Laden festgehalten.

Anlass fuer die Pruefung war ein stiller Fehlgriff: Mozilla leitet auf
"Firefox%20Setup%20156.0.msi" weiter. Unaufgeloest steht vor der 156.0
die 20 aus dem %20 - der Name sah brauchbar aus, lieferte aber nichts.
"""

import importlib.util
import os
import unittest


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win',
                           'ofwhttp.py')
SPEC = importlib.util.spec_from_file_location('ofwhttp', MODULE_PATH)
HTTP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HTTP)


class Antwort:
    """Das Wenige, was gelieferter_name() von einer Antwort braucht."""

    def __init__(self, url, verfuegung=''):
        self._url = url
        self.headers = {'Content-Disposition': verfuegung}

    def geturl(self):
        return self._url


class GelieferterNameTest(unittest.TestCase):

    def namen(self, url, verfuegung=''):
        return HTTP.gelieferter_name(Antwort(url, verfuegung))

    def test_aus_der_zieladresse(self):
        self.assertEqual(
            self.namen('https://dl.beispiel.invalid/x/python-3.14.7-amd64.exe'),
            'python-3.14.7-amd64.exe')

    def test_prozentkodierung_wird_aufgeloest(self):
        self.assertEqual(
            self.namen('https://dl.beispiel.invalid/Firefox%20Setup%20156.0.msi'),
            'Firefox Setup 156.0.msi')

    def test_kodierter_schraegstrich_bleibt_draussen(self):
        """
        Erst aufloesen, dann den Dateinamen nehmen - andersherum wuerde
        aus "%2F" hinterher wieder ein Verzeichnistrenner.
        """
        self.assertEqual(
            self.namen('https://beispiel.invalid/a%2Fsetup.exe'), 'setup.exe')

    def test_content_disposition_geht_vor(self):
        """
        Die Adresse hinter einer Weiterleitung sagt oft nichts - der Kopf
        dagegen nennt den Namen, unter dem gespeichert werden soll.
        """
        self.assertEqual(
            self.namen('https://api.beispiel.invalid/v3/installer/latest/21',
                       'attachment; filename="OpenJDK21U-jre_21.0.12.1_1.msi"'),
            'OpenJDK21U-jre_21.0.12.1_1.msi')

    def test_content_disposition_mit_zeichensatz(self):
        """Die Form nach RFC 5987, mit Sternchen und Zeichensatz."""
        self.assertEqual(
            self.namen('https://beispiel.invalid/laden',
                       "attachment; filename*=UTF-8''VSCodeSetup-x64-1.138.0.exe"),
            'VSCodeSetup-x64-1.138.0.exe')

    def test_weitere_angaben_dahinter(self):
        self.assertEqual(
            self.namen('https://beispiel.invalid/laden',
                       'attachment; filename=setup.exe; size=4096'),
            'setup.exe')

    def test_ein_pfad_im_kopf_zaehlt_nur_als_name(self):
        """
        Ein Server, der "../../etc/passwd" nennt, darf nicht aus dem
        Produktverzeichnis herausfuehren. Der Name wird nur gemerkt,
        nicht zum Speichern benutzt - aber schon das Merken soll nichts
        anderes sein als ein Dateiname.
        """
        self.assertEqual(
            self.namen('https://beispiel.invalid/laden',
                       'attachment; filename="../../etc/passwd"'),
            'passwd')

    def test_ohne_alles(self):
        """
        Eine Adresse ohne Pfad und ohne Kopf nennt keinen Namen. Leer ist
        die richtige Antwort - geraten wird nichts.
        """
        self.assertEqual(self.namen('https://download.beispiel.invalid/'), '')


if __name__ == '__main__':
    unittest.main()
