from fastapi import APIRouter

from . import reviews, mail
from .health import router as health_router
from . import catalog, detections, employees, mock, settings, integration, progress, diagnostic, collection, templates, hr

router = APIRouter(prefix="/api/v1")
router.include_router(health_router)
router.include_router(catalog.router)
router.include_router(mock.router)
router.include_router(detections.router)
router.include_router(employees.router)
router.include_router(settings.router)
router.include_router(integration.router)
router.include_router(progress.router)
router.include_router(diagnostic.router)
router.include_router(collection.router)
router.include_router(templates.router)
router.include_router(hr.router)
from . import rc2
router.include_router(rc2.router)

router.include_router(reviews.router)
router.include_router(mail.router)
