package io.trae.xianyu.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

private val Blue = Color(0xFF2563EB)
private val BlueContainer = Color(0xFFDDE7FF)

private val LightColors = lightColorScheme(
    primary = Blue,
    onPrimary = Color.White,
    primaryContainer = BlueContainer,
    onPrimaryContainer = Color(0xFF001A41),
    secondary = Color(0xFF565E71),
    onSecondary = Color.White,
    background = Color(0xFFF8FAFC),
    onBackground = Color(0xFF1A1F26),
    surface = Color.White,
    onSurface = Color(0xFF1A1F26),
    surfaceVariant = Color(0xFFE2E8F0),
    onSurfaceVariant = Color(0xFF44474F),
    error = Color(0xFFDC2626),
    onError = Color.White
)

private val DarkColors = darkColorScheme(
    primary = Color(0xFFB4C5FF),
    onPrimary = Color(0xFF002E69),
    primaryContainer = Color(0xFF1E40AF),
    onPrimaryContainer = BlueContainer,
    secondary = Color(0xFFBEC6DC),
    onSecondary = Color(0xFF283041),
    background = Color(0xFF0F1419),
    onBackground = Color(0xFFE2E8F0),
    surface = Color(0xFF1A1F26),
    onSurface = Color(0xFFE2E8F0),
    surfaceVariant = Color(0xFF2A2F36),
    onSurfaceVariant = Color(0xFFC5C7D0),
    error = Color(0xFFF87171),
    onError = Color(0xFF410E0B)
)

@Composable
fun XianyuTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit
) {
    MaterialTheme(
        colorScheme = if (darkTheme) DarkColors else LightColors,
        content = content
    )
}
