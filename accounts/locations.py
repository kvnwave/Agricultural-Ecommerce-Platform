"""Keeping the profile's barangay in step with the first published listing.

The listing form already resolves a typed location against the PSGC table, so
the first listing a farmer publishes is evidence of where they trade. Copying
that barangay once saves the farmer typing it again, and leaves the profile
blank when the listing names only a city or province, because those are not a
barangay and a wrong level of place is worse than an empty field.
"""


def capture_barangay(profile, listing):
    """Fill an empty ``profile.barangay`` from a published listing.

    Returns whether the profile changed. A profile that already has a barangay
    is never touched: the owner may have corrected it by hand, and a later
    listing is not a better answer than the owner's own edit.
    """

    # Imported here so importing this module never forces the listings app to
    # load before Django has finished building the app registry.
    from listings.locations import match_location
    from listings.models import Listing, PhilippinePlace

    if profile.barangay:
        return False
    if listing.status != Listing.Status.ACTIVE:
        return False
    if not listing.meetup_location:
        return False

    place = match_location(listing.meetup_location)
    if place is None or place.level != PhilippinePlace.Level.BARANGAY:
        return False

    profile.barangay = place.name
    profile.save(update_fields=["barangay"])
    return True
