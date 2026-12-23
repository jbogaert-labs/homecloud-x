package org.platform.app.telefoon

import android.content.Context
import android.content.SharedPreferences

/** De instellingen van Telefoon koppelen (0.10.0). De sleutel staat versleuteld in de sessie. */
class TelefoonPrefs(context: Context) {
    private val prefs: SharedPreferences =
        context.getSharedPreferences("platform.phone", Context.MODE_PRIVATE)

    var enabled: Boolean
        get() = prefs.getBoolean("enabled", false)
        set(v) = prefs.edit().putBoolean("enabled", v).apply()

    /** De map op het platform voor bestanden van en naar de telefoon (zegt het platform). */
    var folder: String
        get() = prefs.getString("folder", null) ?: "Telefoon"
        set(v) = prefs.edit().putString("folder", v).apply()

    var lastError: String?
        get() = prefs.getString("last_error", null)
        set(v) = prefs.edit().putString("last_error", v).apply()

    /** Verbonden met het platform (de stroom staat open). */
    var connected: Boolean
        get() = prefs.getBoolean("connected", false)
        set(v) = prefs.edit().putBoolean("connected", v).apply()
}
