"""Render entry point: start one automatic worker in the Streamlit process.
Same process = shared market caches, SmartAPI session and provider throttles.
"""
import logging
import os
import sys


def main():
    logging.basicConfig(level=logging.WARNING, format='%(asctime)s [%(name)s] %(message)s')
    if os.environ.get('IMT_AUTOSCAN', '1') != '0':
        import fin1
        from market_data_service import start_service
        try:
            start_service(fin1)
        except Exception:
            # Website can still open; F&O UI clearly reports worker unavailable.
            logging.getLogger('imt.autoscan').exception('Automatic scanner startup failed')
    from streamlit.web.cli import main as streamlit_main
    sys.argv = ['streamlit', 'run', *sys.argv[1:]]
    streamlit_main()

if __name__ == '__main__':
    main()
