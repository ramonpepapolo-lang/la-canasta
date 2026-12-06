# Plantilla del informe mensual de una página (el que va a la prensa y a la web)

Ramon, 4 dic 2026: el informe del mes en la web es EXACTAMENTE el PDF de una página que se manda a la prensa
(mismo título, mismo gráfico, misma página). Nada más. Va en informes/resumen/AAAA-MM-es.pdf y -en.pdf,
y "Leer el informe", la lista de informes e informe.html abren directo ese PDF.

- informe-es.html / informe-en.html: el informe de noviembre 2026 tal como se mandó (el gráfico está dibujado
  en el HTML). Para un mes nuevo: copiar, cambiar números, textos y gráfico con los datos del mes (nunca inventar).
- r2.js: lo pasa a PDF A4 y PNG:  node r2.js <carpeta> <nombre-html-sin-.html> <nombre-pdf-sin-.pdf>
- shotchart.js: saca el gráfico como PNG (para mails y redes).
- Firma: "Ramon Pepa" (nombre completo, desde dic 2026). El de noviembre salió firmado "Ramon P".
- NUNCA pedir en el informe ni en los mails que citen a Ramon o a La Canasta (Ramon, 6 dic 2026).
  El nombre completo aparece solo, en la firma, y así lo usan.
