from fastapi import APIRouter

from app.api.v2.endpoints import (
    welcome,
    users,
    roles,
    locations,
    revenue,
    stages,
    notifications,
    news,
    socials,
    incidents,
    uploads,
    commute,
    commute_travel,
    wallets,
    transactions,
    payment_integrations,
    route_charts,
    subscription_packages,
    analytics,
)


api_router = APIRouter()

# Core / system endpoints
api_router.include_router(welcome.router, tags=["welcome"])

# Auth / users
api_router.include_router(users.router)

# Roles / permissions
api_router.include_router(roles.router)

# Locations
api_router.include_router(locations.router)

# Revenue
api_router.include_router(revenue.router)

# Stages
api_router.include_router(stages.router)

# Notifications (email, SMS, FCM)
api_router.include_router(notifications.router)

# Generic file uploads (image/audio/video)
api_router.include_router(uploads.router)

# Commute / trips
api_router.include_router(commute.router)
api_router.include_router(commute_travel.router)

# Wallets and transactions
api_router.include_router(wallets.router)
api_router.include_router(transactions.router)
api_router.include_router(route_charts.router)
api_router.include_router(subscription_packages.router)
api_router.include_router(analytics.router)

# Payment integrations (Zabure Pay, etc.)
api_router.include_router(payment_integrations.router)

# News / blog
api_router.include_router(news.router)

# Social cross-posting (news → external channels)
api_router.include_router(socials.router)

# Incidents (KLA Connect parity)
api_router.include_router(incidents.router)