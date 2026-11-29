"""Export-only PWA integration kit; never modifies approved source or preview permissions."""
import json


def kit(plan):
    title=plan['title']
    manifest={'id':'./','name':title,'short_name':title[:24],'start_url':'./','scope':'./',
        'display':'standalone','icons':[{'src':'icon.svg','sizes':'any','type':'image/svg+xml','purpose':'any'}]}
    icon='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 192 192"><rect width="192" height="192" rx="40" fill="#164e63"/><path d="M48 48h40v40H48zm56 0h40v40h-40zM48 104h40v40H48zm56 0h40v40h-40z" fill="#fff"/></svg>'
    return {'pwa-preparation/manifest.webmanifest':json.dumps(manifest,ensure_ascii=False,indent=2),
        'pwa-preparation/icon.svg':icon,
        'pwa-preparation/README.md':'''# PWA preparation kit — integration required

This kit is supplemental and is not connected to the approved application. The original source/hashes and preview
remain unchanged. It does not make this prototype installable and provides no offline operation.

Before delivery as a PWA:
1. Create a new reviewed design version for PWA delivery. Keep the original version reproducible.
2. Choose approved icons/branding; supply appropriate raster icons for target device compatibility. The SVG is an
   original placeholder, not a verified Android/iOS app icon.
3. Serve the manifest and icons from the application's own stable origin; add a local rel=manifest link to HTML.
   Paths above assume the manifest is copied to the application root. Recheck scope/start_url after any subpath move.
4. Add routes through a reviewed runtime revision, then run Docker acceptance and fresh browser-source review.
5. Test installation, standalone navigation, touch/keyboard, lifecycle and form errors on actual target devices.
6. Use HTTPS for public device access. The ephemeral loopback preview is not a hosted mobile app.

Offline caching/service workers are not enabled: the preview CSP currently forbids workers. Do not bypass it.
Any future offline mode needs explicit data synchronization/conflict rules and an isolated security review.
No APK/IPA, app-store publication, authentication or production-readiness claim is included.
'''}
