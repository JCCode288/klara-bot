# Klara architecture document — sources

Rebuild the diagrams and the PDF:

    sudo apt-get install graphviz fonts-dejavu      # once
    pip install reportlab pillow
    mkdir -p doc && mv 0*.md 10_*.md doc/           # Markdown chapters
    (cd diagrams && python3 gen.py)                 # renders all figures (PNG) from code
    python3 build_pdf.py Klara-Software-Architecture-v1.0.pdf

`diagrams/gen.py` is diagrams-as-code: module, component, quanta, deployment, provider, playback,
ERD, event-backbone and state-machine diagrams. Edit it in the same pull request as the code it describes.
