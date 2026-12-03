import logging
from logging.handlers import RotatingFileHandler
def setup(level):
    logging.basicConfig(level=level, handlers=[logging.StreamHandler(),RotatingFileHandler('logs/app.log',maxBytes=5*1024*1024,backupCount=3,encoding='utf-8')],format='%(asctime)s %(levelname)s %(message)s')

